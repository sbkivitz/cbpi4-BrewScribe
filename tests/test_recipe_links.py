"""Durable, prospective recipe intent; no inferred readings or host controls."""

import copy
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from cbpi4_BrewScribe.__main__ import DevelopmentServer
from cbpi4_BrewScribe.bridge import CraftBeerPiBridge
from cbpi4_BrewScribe.recipes import recipe_state
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore, Entry


def host_recipe():
    return {
        "basic": {"name": "Current recipe", "brewing_reference": {
            "mash_water": {"value": 20, "unit": "l"}, "grist": {"value": 5, "unit": "kg"},
        }},
        "steps": [
            {"id": "mash", "name": "Mash", "type": "MashStep", "status": "I",
             "props": {"Kettle": "mash-id", "Temp": 67, "_elapsed": 0}},
            {"id": "boil", "name": "Boil", "type": "BoilStep", "status": "D", "props": {}},
        ],
    }


class RecipeLinkTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "brewday.sqlite3"
        self.store = BrewDayStore(self.path)
        self.raw = host_recipe()
        self.host = Mock(side_effect=lambda: copy.deepcopy(self.raw))
        self.service = BrewDayService(self.store, recipe=self.host)
        self.day = self.store.start_day(recipe={"name": "Original day snapshot"}, targets={"goal": 1})
        self.target = f"/api/days/{self.day.day_id}"

    def intent(self, recipe=None):
        return {"entry_id": str(uuid4()), "recipe": recipe_state(self.raw) if recipe is None else recipe}

    def confirm(self, body=None, service=None):
        return (service or self.service).handle("POST", self.target + "/recipe-link", body or self.intent())[1]

    def assert_api_error(self, status, body, service=None, target=None):
        with self.assertRaises(APIError) as caught:
            (service or self.service).handle("POST", target or self.target + "/recipe-link", body)
        self.assertEqual(caught.exception.status, status, str(caught.exception))

    def manual(self, kind="note", link_id=None):
        values = {
            "note": {"text": "Actual note"},
            "volume": {"vessel": "BK", "value": 20, "unit": "l"},
            "gravity": {"vessel": "BK", "instrument": "hydrometer", "value": 1.050, "scale": "sg"},
            "ph": {"vessel": "Mash", "value": 5.4},
            "addition": {"vessel": "BK", "name": "Hops", "amount": 20, "unit": "g"},
        }
        data = values[kind]
        if link_id is not None:
            data["recipe_link_id"] = link_id
        return {
            "entry_id": str(uuid4()), "kind": kind, "occurred_at": "1970-01-01T00:00:00Z",
            "source_id": "offline-browser", "data": data,
        }

    def test_one_click_hop_slot_preserves_recipe_actual_quantity_and_retry_identity(self):
        link = self.confirm()["recipe_link"]
        entry = self.manual("addition", link["entry_id"])
        entry["data"].update(name="Calypso", amount=1.5, unit="oz",
                             addition_type="hops", quantity_input="1.50 oz",
                             recipe_hop_key="whirlpool:Notification")
        body = {"entries": [entry]}
        first = self.service.handle("POST", self.target + "/entries", body)
        self.assertEqual(first[1]["entries"][0]["data"], entry["data"])
        self.assertEqual(self.service.handle("POST", self.target + "/entries", body), first)
        self.assertEqual(len([item for item in self.store.entries(self.day.day_id)
                              if item.kind == "addition"]), 1)
        for invalid in (
            {"recipe_link_id": None}, {"addition_type": "water"},
            {"recipe_hop_key": ""}, {"recipe_hop_key": "x" * 257},
        ):
            changed = copy.deepcopy(entry)
            changed["entry_id"] = str(uuid4())
            changed["data"].update(invalid)
            self.assert_api_error(400, {"entries": [changed]},
                                  target=self.target + "/entries")

    def test_native_reminder_runtime_metadata_does_not_change_the_confirmed_recipe(self):
        link = self.confirm()["recipe_link"]
        before = self.service.observe_recipe()["recipe"]
        entries = self.store.entries(self.day.day_id)
        self.raw["basic"]["_mash_ph_reminder"] = {
            "state": "pending", "run_id": "native-run", "step_id": "mash",
            "confirmed_at": 10000, "due_at": 10900,
        }
        self.assertEqual(self.service.observe_recipe()["recipe"], before)
        self.assertEqual(self.store.entries(self.day.day_id), entries)
        snapshot = self.service.handle("GET", self.target)[1]
        self.assertEqual(snapshot["recipe_link"]["entry_id"], link["entry_id"])

    def test_recipe_fining_is_an_addition_in_tablets_not_hop_weight(self):
        link = self.confirm()["recipe_link"]
        entry = self.manual("addition", link["entry_id"])
        entry["data"].update(name="Whirlfloc", amount=1, unit="tablet", addition_type="fining",
                             quantity_input="1 Tablet", recipe_addition_key="boil:Hop_3_text")
        body = {"entries": [entry]}
        first = self.service.handle("POST", self.target + "/entries", body)
        self.assertEqual(first[1]["entries"][0]["data"], entry["data"])
        self.assertEqual(self.service.handle("POST", self.target + "/entries", body), first)
        self.assertNotIn("recipe_hop_key", first[1]["entries"][0]["data"])
        for invalid in (
            {"recipe_link_id": None}, {"addition_type": "hops"},
            {"recipe_addition_key": ""}, {"recipe_addition_key": "x" * 257},
            {"alpha_acid_percent": 10},
        ):
            changed = copy.deepcopy(entry)
            changed["entry_id"] = str(uuid4())
            changed["data"].update(invalid)
            self.assert_api_error(400, {"entries": [changed]}, target=self.target + "/entries")

    def test_confirm_is_one_trusted_server_intent_without_completed_steps_or_readings(self):
        before = self.store.entries(self.day.day_id)
        body = self.intent()
        self.raw["steps"][0]["status"] = "A"
        accepted = self.confirm(body)
        receipt = accepted["recipe_link"]
        added = self.store.entries(self.day.day_id)[len(before):]
        self.assertEqual(len(added), 1)
        entry = added[0]
        self.assertEqual((entry.kind, entry.source_id, entry.data["event"]),
                         ("step", "server", "recipe_link_confirmed"))
        self.assertEqual(receipt, {
            "entry_id": body["entry_id"], "recipe": recipe_state(self.raw),
            "confirmed_at": entry.occurred_at, "sequence": entry.sequence,
        })
        self.assertEqual(entry.received_at, entry.occurred_at)
        self.assertTrue(entry.timing["source_clock_trusted"])
        self.assertEqual(entry.timing["source_clock"], {
            key: entry.timing["received_clock"][key] for key in ("clock_id", "monotonic_ms")
        })
        self.assertEqual(self.store.recipe_prompts(self.day.day_id), [])
        self.assertEqual(self.store.get_day(self.day.day_id), self.day)
        self.assertEqual(self.confirm(body), accepted)
        self.assertEqual(self.store.entries(self.day.day_id), before + added)

    def test_snapshot_receipt_survives_incremental_cursor_second_client_and_restart(self):
        self.assertIsNone(self.service.handle("GET", self.target)[1]["recipe_link"])
        receipt = self.confirm()["recipe_link"]
        for service in (self.service, BrewDayService(self.store), BrewDayService(BrewDayStore(self.path))):
            _, snapshot = service.handle("GET", self.target + f"?after_sequence={receipt['sequence']}")
            self.assertEqual(snapshot["entries"], [])
            self.assertEqual(snapshot["recipe_link"], receipt)
            self.assertEqual(snapshot["day"]["recipe"], self.day.recipe)
        self.assertEqual(self.store.snapshot(self.day.day_id)["recipe_link"], receipt)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)

    def test_recipe_link_route_rejects_non_post_and_unknown_day(self):
        with self.assertRaises(APIError) as caught:
            self.service.handle("GET", self.target + "/recipe-link")
        self.assertEqual(caught.exception.status, 405)
        self.assert_api_error(404, self.intent(), target=f"/api/days/{uuid4()}/recipe-link")
        self.assertEqual(self.host.call_count, 0)

    def test_retry_ignores_runtime_status_and_never_requires_current_host_or_open_log(self):
        body = self.intent()
        receipt = self.confirm(body)["recipe_link"]
        self.raw["steps"][0]["status"] = "A"
        retry = copy.deepcopy(body)
        retry["recipe"]["steps"][0]["status"] = "E"
        self.assertEqual(self.confirm(retry)["recipe_link"], receipt)
        self.raw["basic"]["name"] = "Different current recipe"
        self.assertEqual(self.confirm(body)["recipe_link"], receipt)
        self.host.side_effect = OSError("host disappeared")
        self.assertEqual(self.confirm(body)["recipe_link"], receipt)
        self.store.finish_day(self.day.day_id)
        restarted = BrewDayService(BrewDayStore(self.path))
        self.assertEqual(self.confirm(body, restarted)["recipe_link"], receipt)
        self.assertEqual(self.confirm(body, restarted)["day"]["status"], "finished")
        self.assertEqual(self.host.call_count, 1)
        self.assert_api_error(409, self.intent(), service=restarted)
        self.assert_api_error(409, {"entry_id": str(uuid4()), "recipe": None}, service=restarted)

    def test_reused_id_conflicts_for_another_recipe_intent_other_day_and_other_kind(self):
        body = self.intent()
        receipt = self.confirm(body)["recipe_link"]
        self.assert_api_error(409, {**body, "recipe": None})
        # The same recipe with a setting changed since is the same confirmation sent again, not another one
        changed = copy.deepcopy(body)
        changed["recipe"]["steps"][0]["props"]["Temp"] = 68
        self.assertEqual(self.confirm(changed)["recipe_link"], receipt)
        renamed = copy.deepcopy(body)
        renamed["recipe"]["steps"][0]["name"] = "Another mash"
        self.assert_api_error(409, renamed)
        manual = self.manual()
        self.service.handle("POST", self.target + "/entries", {"entries": [manual]})
        self.assert_api_error(409, {**body, "entry_id": manual["entry_id"]})
        other = self.store.append_server(self.day.day_id, "equipment", {"event": "unrelated"})
        self.assert_api_error(409, {**body, "entry_id": other.entry_id})
        self.store.finish_day(self.day.day_id)
        second = self.store.start_day()
        self.assert_api_error(409, body, target=f"/api/days/{second.day_id}/recipe-link")
        self.assertEqual(self.host.call_count, 1)

    def test_another_recipe_returns_409_without_saving_but_a_changed_setting_links_the_recipe_as_it_is_now(self):
        body = self.intent()
        before = self.store.snapshot(self.day.day_id)
        self.raw["basic"]["name"] = "Another recipe"
        self.assert_api_error(409, body)
        self.raw = host_recipe()
        self.raw["steps"].append({"id": "chill", "name": "Chill", "type": "CooldownStep", "status": "I", "props": {}})
        self.assert_api_error(409, body)
        self.assertEqual(self.store.snapshot(self.day.day_id), before)
        # A temperature or a planned amount changed since the page read the recipe leaves it the same recipe
        self.raw = host_recipe()
        self.raw["steps"][0]["props"]["Temp"] = 68
        self.raw["basic"]["brewing_reference"]["grist"]["value"] = 6
        self.assertEqual(self.confirm(body)["recipe_link"]["recipe"], recipe_state(self.raw))

    def new_day(self):
        self.store.finish_day(self.day.day_id)
        self.day = self.store.start_day()
        self.target = f"/api/days/{self.day.day_id}"

    @staticmethod
    def loaded(name, statuses):
        """CraftBeerPi's recipe after LOAD of `name`: steps with new IDs, one for each state in statuses."""
        return {"basic": {"name": name}, "steps": [
            {"id": uuid4().hex[:22], "name": f"Rest {number}", "type": "MashStep", "status": status,
             "props": {"Kettle": "mash-id", "Temp": 67}} for number, status in enumerate(statuses, 1)]}

    def link_then_load(self, statuses, before_load=None, loaded="II"):
        """A new log linked to CraftBeerPi's recipe, its steps in the states given; before_load(link) for what happens
        next; then another recipe loaded, its steps in the states `loaded`. Returns the link the log was given, and
        the one it has once BrewScribe has seen the other recipe."""
        self.new_day()
        self.raw = self.loaded("Old recipe", statuses)
        link = self.confirm()["recipe_link"]
        self.service.observe_recipe()
        if before_load is not None:
            before_load(link)
        self.raw = self.loaded("New recipe", loaded)
        self.service.observe_recipe()
        return link, self.service.handle("GET", self.target)[1]["recipe_link"]

    def test_a_recipe_loaded_before_anything_happened_with_the_followed_one_is_followed_in_its_place(self):
        # The log started first, linked to what CraftBeerPi had: steps waiting, or all done before the log
        for statuses in ("II", "DD"):
            with self.subTest(statuses=statuses):
                link, followed = self.link_then_load(statuses)
                self.assertNotEqual(followed["entry_id"], link["entry_id"])
                self.assertGreater(followed["sequence"], link["sequence"])
                self.assertEqual(followed["recipe"], recipe_state(self.raw))
                entry = next(item for item in self.store.entries(self.day.day_id)
                             if item.entry_id == followed["entry_id"])
                self.assertEqual(entry.data, {"event": "recipe_link_confirmed", "recipe": recipe_state(self.raw),
                                              "automatic": True})
        # A reading names the new link, and the report says why the brew follows it
        self.service.handle("POST", self.target + "/entries", {"entries": [self.manual(link_id=followed["entry_id"])]})
        self.store.finish_day(self.day.day_id)
        with zipfile.ZipFile(self.service.summaries.download(self.day.day_id).path) as bundle:
            shown = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", bundle.read("summary.html").decode()))
        self.assertIn("Following recipe: Old recipe", shown)
        self.assertIn("Following recipe: New recipe, loaded before any step had run", shown)

    def test_a_recipe_loaded_once_something_happened_with_the_followed_one_waits_for_the_brewer(self):
        def step_ran(link):
            self.raw["steps"][0]["status"] = "A"
            self.service.observe_recipe()

        def reading(link):
            entry = self.manual(link_id=link["entry_id"].upper())
            self.service.handle("POST", self.target + "/entries", {"entries": [entry]})

        def unlinked(link):
            self.confirm({"entry_id": str(uuid4()), "recipe": None})

        for case, statuses, before_load, loaded in (
            ("a step ran while the log watched", "II", step_ran, "II"),
            ("part done when linked", "DI", None, "II"),
            ("running when linked", "AI", None, "II"),
            ("a reading names the link", "II", reading, "II"),
            ("the brewer unlinked it", "II", unlinked, "II"),
            ("the recipe loaded has no steps", "II", None, ""),
        ):
            with self.subTest(case=case):
                link, now = self.link_then_load(statuses, before_load, loaded)
                if before_load is unlinked:
                    self.assertIsNone(now["recipe"])
                else:
                    self.assertEqual(now["entry_id"], link["entry_id"])
                self.assertFalse(any(entry.data.get("automatic") for entry in self.store.entries(self.day.day_id)))

    def test_new_confirmation_needs_host_and_rejects_empty_or_malformed_host(self):
        body = self.intent()
        self.assert_api_error(503, body, service=BrewDayService(self.store))
        for raw in (None, {}, {"basic": {"name": 1}, "steps": []},
                    {"basic": {"name": "x"}, "steps": [{"id": "bad"}]}):
            with self.subTest(raw=raw):
                self.host.side_effect = None
                self.host.return_value = raw
                self.assert_api_error(503, body)
        self.host.side_effect = OSError("read-only host unavailable")
        self.assert_api_error(503, body)
        self.host.side_effect = None
        self.host.return_value = {"basic": {}, "steps": []}
        self.assert_api_error(409, {"entry_id": str(uuid4()), "recipe": {"name": "", "steps": []}})
        self.assertIsNone(self.store.snapshot(self.day.day_id)["recipe_link"])

    def test_unnamed_recipe_with_valid_steps_can_be_confirmed_and_reported_honestly(self):
        self.raw["basic"]["name"] = ""
        accepted = self.confirm()
        self.assertEqual(accepted["recipe_link"]["recipe"]["name"], "")
        self.store.finish_day(self.day.day_id)
        bundle = self.service.summaries.download(self.day.day_id)
        with zipfile.ZipFile(bundle.path) as archive:
            self.assertIn("Unnamed recipe", archive.read("summary.html").decode())

    def test_malformed_or_non_normalized_body_is_400_not_silently_trusted(self):
        body = self.intent()
        malformed = [None, [], {}, {"entry_id": str(uuid4())}, {**body, "entry_id": "bad"},
                     {**body, "entry_id": "x" * 129}, {**body, "unknown": 1},
                     {**body, "recipe": self.raw}, {**body, "recipe": {"name": 0, "steps": []}},
                     {**body, "recipe": {"name": "x", "steps": {}}},
                     {**body, "recipe": {"name": "x", "steps": [None]}}]
        for change in (
            lambda value: value.update(name="x" * 257),
            lambda value: value.update(steps=[value["steps"][0]] * 1001),
            lambda value: value["steps"][0].update(status="bad"),
            lambda value: value["steps"][0].update(status=[]),
            lambda value: value["steps"].append(copy.deepcopy(value["steps"][0])),
            lambda value: value["steps"][0]["props"].update(Temp=float("nan")),
            lambda value: value["steps"][0]["props"].update(Temp=object()),
            lambda value: value["steps"][0]["props"].update(_elapsed=1),
            lambda value: value["reference_values"].update(mash_ph_target=5.4),
            lambda value: value.update(reference_input=[]),
            lambda value: value["steps"][0]["props"].update(Description="x" * (1024 * 1024)),
            # A recipe file path CraftBeerPi never writes, or one of the pair without the other
            lambda value: value.update(source_xml="../step_data.json", source_xml_recipe="Current recipe"),
            lambda value: value.update(source_xml="recipes/current-id.xml"),
        ):
            recipe = copy.deepcopy(body["recipe"])
            change(recipe)
            malformed.append({**body, "recipe": recipe})
        for value in malformed:
            with self.subTest(value=str(value)[:100]):
                self.assert_api_error(400, value)
        self.assertEqual(self.host.call_count, 0)
        self.assertEqual(len(self.store.entries(self.day.day_id)), 1)

    def test_reference_warnings_from_actual_normalizer_remain_valid_snapshots(self):
        for reference in ({"grist": {"value": "unknown", "unit": "kg"}}, "invalid metadata"):
            self.raw["basic"]["brewing_reference"] = reference
            receipt = self.confirm()["recipe_link"]
            self.assertEqual(receipt["recipe"], recipe_state(self.raw))
            self.assertIn("warnings", receipt["recipe"]["reference_values"])

    def test_a_recipe_from_the_recipe_book_links_with_the_file_it_came_from(self):
        own = {"source_xml": "recipes/current-id.xml", "source_xml_recipe": "Current recipe"}
        self.raw["basic"].update(own)
        receipt = self.confirm()["recipe_link"]
        self.assertEqual({key: receipt["recipe"][key] for key in own}, own)
        # A page that sent the recipe as it was before CraftBeerPi named its file confirms the same recipe
        earlier = {key: value for key, value in recipe_state(self.raw).items() if key not in own}
        self.assertEqual(self.confirm(self.intent(earlier))["recipe_link"]["recipe"], recipe_state(self.raw))

    def test_browser_json_number_round_trip_preserves_definition_and_retry_identity(self):
        self.raw["steps"][0]["props"]["Temp"] = 67.0
        self.raw["basic"]["brewing_reference"]["mash_water"]["value"] = 20.0
        body = self.intent()
        body = json.loads(json.dumps(body), parse_float=lambda text: (
            int(float(text)) if float(text).is_integer() else float(text)
        ))
        self.assertIsInstance(body["recipe"]["reference_values"]["mash_water"]["value"], int)
        receipt = self.confirm(body)["recipe_link"]
        self.assertEqual(receipt["recipe"], recipe_state(self.raw))
        self.host.side_effect = OSError("host disappeared")
        self.assertEqual(self.confirm(body)["recipe_link"], receipt)

    def test_null_unlinks_without_host_preserves_history_and_retries_after_close(self):
        original = self.confirm()["recipe_link"]
        before = self.store.entries(self.day.day_id)
        self.service.recipe = None
        body = {"entry_id": str(uuid4()), "recipe": None}
        removed = self.confirm(body)["recipe_link"]
        self.assertIsNone(removed["recipe"])
        self.assertGreater(removed["sequence"], original["sequence"])
        self.assertEqual(self.store.entries(self.day.day_id)[:-1], before)
        self.assertEqual(self.store.entries(self.day.day_id)[-1].data, {
            "event": "recipe_link_removed", "recipe": None, "recipe_name": "Current recipe",
        })
        self.assertEqual(self.service.handle("GET", self.target)[1]["recipe_link"], removed)
        self.store.finish_day(self.day.day_id)
        self.assertEqual(self.confirm(body)["recipe_link"], removed)
        self.assert_api_error(409, {**body, "recipe": recipe_state(self.raw)})

    def test_multiple_services_concurrently_retry_one_id_without_duplicate_intent(self):
        body = self.intent()

        def confirm(_):
            return self.confirm(body, BrewDayService(BrewDayStore(self.path), recipe=lambda: copy.deepcopy(self.raw)))

        with ThreadPoolExecutor(max_workers=4) as executor:
            receipts = list(executor.map(confirm, range(4)))
        self.assertTrue(all(result == receipts[0] for result in receipts))
        self.assertEqual(len(self.store.entries(self.day.day_id)), 2)

    def test_transaction_failure_rolls_back_intent_timing_and_clock_together(self):
        body = self.intent()
        before = self.store.snapshot(self.day.day_id)
        clocks = self.store.clock_observations()
        insert = self.store._insert_entry

        def fail_after_insert(*args, **kwargs):
            insert(*args, **kwargs)
            raise sqlite3.OperationalError("simulated write failure")

        with patch.object(self.store, "_insert_entry", side_effect=fail_after_insert):
            with self.assertRaises(sqlite3.OperationalError):
                self.confirm(body)
        self.assertEqual(self.store.snapshot(self.day.day_id), before)
        self.assertEqual(self.store.clock_observations(), clocks)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM entry_timing").fetchone()[0], 1)
        receipt = self.confirm(body)["recipe_link"]
        self.assertEqual(receipt["entry_id"], body["entry_id"])
        self.assertEqual(receipt["sequence"], before["last_sequence"] + 1)

    def test_all_manual_kinds_accept_explicit_link_without_prompt_and_retry_offline(self):
        body = self.intent()
        receipt = self.confirm(body)["recipe_link"]
        entries = [self.manual(kind, receipt["entry_id"]) for kind in ("volume", "gravity", "ph", "addition", "note")]
        before = self.store.entries(self.day.day_id)
        self.store.finish_day(self.day.day_id)
        old_archive = self.service.summaries.download(self.day.day_id)
        old_bytes = old_archive.path.read_bytes()
        offline = BrewDayService(BrewDayStore(self.path))
        self.assertEqual(self.confirm(body, offline)["recipe_link"], receipt)
        _, accepted = offline.handle("POST", self.target + "/entries", {"entries": entries})
        _, retry = offline.handle("POST", self.target + "/entries", {"entries": entries})
        self.assertEqual(accepted, retry)
        self.assertEqual([entry["data"] for entry in accepted["entries"]], [entry["data"] for entry in entries])
        self.assertTrue(all("recipe_prompt_id" not in entry["data"] for entry in accepted["entries"]))
        self.assertEqual(self.store.entries(self.day.day_id)[:len(before)], before)
        self.assertNotEqual(self.service.summaries.download(self.day.day_id).path, old_archive.path)
        self.assertEqual(old_archive.path.read_bytes(), old_bytes)

    def test_old_draft_link_is_still_valid_after_reconfirmation_and_unlink(self):
        original = self.confirm()["recipe_link"]
        self.raw["basic"]["name"] = "Second recipe"
        newer = self.confirm()["recipe_link"]
        self.confirm({"entry_id": str(uuid4()), "recipe": None})
        entries = [self.manual(link_id=link["entry_id"]) for link in (original, newer)]
        _, response = self.service.handle("POST", self.target + "/entries", {"entries": entries})
        self.assertEqual([entry["data"]["recipe_link_id"] for entry in response["entries"]],
                         [original["entry_id"], newer["entry_id"]])
        self.assertIsNone(self.store.snapshot(self.day.day_id)["recipe_link"]["recipe"])

    def test_manual_link_references_validate_day_kind_event_uuid_and_atomic_batch(self):
        receipt = self.confirm()["recipe_link"]
        removal = self.confirm({"entry_id": str(uuid4()), "recipe": None})["recipe_link"]
        note = self.store.append(self.day.day_id, [Entry(
            str(uuid4()), "note", "2026-10-25T00:00:00Z", "test", {"text": "unrelated"},
        )])[0]
        spoof = self.store.append(self.day.day_id, [Entry(
            str(uuid4()), "step", "2026-10-25T00:00:00Z", "server",
            {"event": "recipe_link_confirmed", "recipe": receipt["recipe"]},
        )])[0]
        equipment = self.store.append_server(self.day.day_id, "equipment", {
            "event": "recipe_link_confirmed", "recipe": receipt["recipe"],
        })
        unrelated = self.store.append_server(self.day.day_id, "step", {"event": "recipe_observed"})
        for invalid in (str(uuid4()), "bad", "x" * 129, [], {}, True, "",
                        removal["entry_id"], note.entry_id, spoof.entry_id, equipment.entry_id, unrelated.entry_id):
            with self.subTest(invalid=invalid):
                entry = self.manual()
                entry["data"]["recipe_link_id"] = invalid
                before = self.store.entries(self.day.day_id)
                self.assert_api_error(400, {"entries": [self.manual(), entry]}, target=self.target + "/entries")
                self.assertEqual(self.store.entries(self.day.day_id), before)
        entry = self.manual()
        entry["data"]["recipe_link_id"] = None
        self.assert_api_error(400, {"entries": [entry]}, target=self.target + "/entries")
        self.store.finish_day(self.day.day_id)
        second = self.store.start_day()
        self.assert_api_error(400, {"entries": [self.manual(link_id=receipt["entry_id"])]},
                              target=f"/api/days/{second.day_id}/entries")

    def test_report_resolves_no_prompt_links_names_intent_clock_and_original_id(self):
        original = self.confirm()["recipe_link"]
        raw_id = original["entry_id"].upper()
        entry = self.manual(link_id=raw_id)
        self.service.handle("POST", self.target + "/entries", {"entries": [entry]})
        self.raw["basic"]["name"] = "Second <recipe>"
        self.confirm()
        self.confirm({"entry_id": str(uuid4()), "recipe": None})
        self.store.finish_day(self.day.day_id)
        download = self.service.summaries.download(self.day.day_id)
        with zipfile.ZipFile(download.path) as bundle:
            summary = json.loads(bundle.read("summary.json"))
            page = bundle.read("summary.html").decode()
        saved = next(value for value in summary["entries"] if value["entry_id"] == entry["entry_id"])
        self.assertEqual(saved["data"]["recipe_link_id"], raw_id)
        shown = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
        for text in ("Following recipe: Current recipe", "Following recipe: Second &lt;recipe&gt;",
                     "Stopped following Second &lt;recipe&gt;", "Recipe Second &lt;recipe&gt;"):
            self.assertIn(text, shown)
        self.assertNotIn("Second <recipe>", page)
        self.assertNotIn(raw_id, page)
        self.assertEqual(self.service.summaries.download(self.day.day_id).path, download.path)

    def test_confirmation_does_not_relabel_existing_manual_entries_or_archive_cutoffs(self):
        manual = self.manual()
        self.service.handle("POST", self.target + "/entries", {"entries": [manual]})
        before = self.store.entries(self.day.day_id)
        self.confirm()
        self.assertEqual(self.store.entries(self.day.day_id)[:len(before)], before)
        self.assertNotIn("recipe_link_id", self.store.entries(self.day.day_id)[-2].data)
        self.assertIsNone(self.store.temperature_boundaries(self.day.day_id))

    def test_read_only_recipe_callback_works_through_development_http(self):
        server = DevelopmentServer(0, self.store, recipe=lambda: copy.deepcopy(self.raw))
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            origin = f"http://127.0.0.1:{server.server_port}"
            request = urllib.request.Request(
                origin + self.target + "/recipe-link",
                data=json.dumps(self.intent()).encode(),
                headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                receipt = json.load(response)["recipe_link"]
            with urllib.request.urlopen(origin + self.target + f"?after_sequence={receipt['sequence']}", timeout=5) as response:
                self.assertEqual(json.load(response)["recipe_link"], receipt)
        finally:
            server.shutdown()
            thread.join(timeout=10)
            server.server_close()
            self.assertFalse(thread.is_alive())


class RecipeLinkBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.raw = host_recipe()
        self.host_threads = []
        loop_thread = threading.get_ident()

        class Props:
            def to_dict(inner):
                self.host_threads.append(threading.get_ident())
                self.assertEqual(threading.get_ident(), loop_thread)
                return self.raw["steps"][0]["props"]

        self.cbpi = SimpleNamespace(
            config_folder=SimpleNamespace(configFolderPath=str(root)), config={"TEMP_UNIT": "F"},
            log=SimpleNamespace(logsFolderPath=str(root), _flush_datalogger=Mock(
                side_effect=AssertionError("Recipe links must not flush or control hardware"))),
            step=SimpleNamespace(basic_data=self.raw["basic"], profile=[SimpleNamespace(
                id="mash", name="Mash", type="MashStep", status=SimpleNamespace(value="I"), props=Props(),
            )]),
        )
        self.bridge = CraftBeerPiBridge(self.cbpi)
        self.day = self.bridge.service.store.start_day()
        self.target = f"/api/days/{self.day.day_id}/recipe-link"

    async def test_copy_runs_on_host_event_loop_then_detached_snapshot_enters_worker(self):
        body = {"entry_id": str(uuid4()), "recipe": recipe_state(self.bridge._recipe())}
        self.host_threads.clear()
        handle = self.bridge.service.handle
        observed = []
        loop_thread = threading.get_ident()

        def process(method, target, request, **kwargs):
            observed.append(threading.get_ident())
            self.assertNotEqual(threading.get_ident(), loop_thread)
            self.raw["steps"][0]["props"]["Temp"] = 99
            return handle(method, target, request, **kwargs)

        with patch.object(self.bridge.service, "handle", side_effect=process):
            status, accepted = await self.bridge.handle("POST", self.target, body)
        self.assertEqual(status, 200)
        self.assertEqual(accepted["recipe_link"]["recipe"]["steps"][0]["props"]["Temp"], 67)
        self.assertEqual(self.host_threads, [loop_thread])
        self.assertEqual(len(observed), 1)
        self.cbpi.log._flush_datalogger.assert_not_called()

    async def test_retry_and_unlink_do_not_read_missing_host_including_after_close(self):
        body = {"entry_id": str(uuid4()), "recipe": recipe_state(self.bridge._recipe())}
        _, accepted = await self.bridge.handle("POST", self.target, body)
        del self.cbpi.step
        with patch.object(self.bridge, "_recipe", side_effect=AssertionError("Host must not be read")):
            self.assertEqual(await self.bridge.handle("POST", self.target, body), (200, accepted))
            removed_body = {"entry_id": str(uuid4()), "recipe": None}
            _, removed = await self.bridge.handle("POST", self.target, removed_body)
            self.bridge.service.store.finish_day(self.day.day_id)
            _, replay = await self.bridge.handle("POST", self.target, body)
            self.assertEqual(replay["recipe_link"], accepted["recipe_link"])
            _, replay = await self.bridge.handle("POST", self.target, removed_body)
            self.assertEqual(replay["recipe_link"], removed["recipe_link"])
        self.cbpi.log._flush_datalogger.assert_not_called()

    async def test_unavailable_or_malformed_host_and_bad_intent_keep_explicit_status(self):
        body = {"entry_id": str(uuid4()), "recipe": recipe_state(self.bridge._recipe())}
        del self.cbpi.step
        with self.assertLogs("cbpi4_BrewScribe.bridge", level="ERROR"):
            with self.assertRaises(APIError) as caught:
                await self.bridge.handle("POST", self.target, body)
        self.assertEqual(caught.exception.status, 503)
        for invalid, status in (({}, 400), ({**body, "entry_id": "bad"}, 400)):
            with self.assertRaises(APIError) as caught:
                await self.bridge.handle("POST", self.target, invalid)
            self.assertEqual(caught.exception.status, status)
        self.bridge.service.store.finish_day(self.day.day_id)
        with self.assertRaises(APIError) as caught:
            await self.bridge.handle("POST", self.target, body)
        self.assertEqual(caught.exception.status, 409)

    async def test_link_receipt_is_not_lost_if_another_client_accepted_before_host_copy_failed(self):
        body = {"entry_id": str(uuid4()), "recipe": recipe_state(self.bridge._recipe())}
        check = self.bridge.service.recipe_link_retry
        first_check = True

        def preflight(day_id, request):
            nonlocal first_check
            result = check(day_id, request)
            if first_check:
                first_check = False
                BrewDayService(self.bridge.service.store, recipe=lambda: {
                    "basic": self.raw["basic"], "steps": [self.raw["steps"][0]],
                }).handle("POST", self.target, request)
            return result

        with patch.object(self.bridge.service, "recipe_link_retry", side_effect=preflight):
            with patch.object(self.bridge, "_recipe", side_effect=ValueError("host disappeared")):
                with self.assertLogs("cbpi4_BrewScribe.bridge", level="ERROR"):
                    status, response = await self.bridge.handle("POST", self.target, body)
        self.assertEqual(status, 200)
        self.assertEqual(response["recipe_link"]["entry_id"], body["entry_id"])
        self.assertEqual(len(self.bridge.service.store.entries(self.day.day_id)), 2)


try:
    from aiohttp import web, CookieJar
    from aiohttp.test_utils import TestClient, TestServer
    from aiohttp_auth import auth
    from aiohttp_session import session_middleware
    from aiohttp_session.cookie_storage import EncryptedCookieStorage
    from cbpi4_BrewScribe.cbpi_extension import BrewScribeExtension
    HOST_AVAILABLE = True
except ModuleNotFoundError as error:
    if error.name not in {"aiohttp", "aiohttp_auth", "aiohttp_session", "cbpi"}:
        raise
    HOST_AVAILABLE = False


@unittest.skipUnless(HOST_AVAILABLE, "Use the existing CraftBeerPi interpreter for host integration tests")
class RecipeLinkInstalledHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        policy = auth.SessionTktAuthentication(os.urandom(32), 60, include_ip=True)
        app = web.Application(middlewares=[
            session_middleware(EncryptedCookieStorage(os.urandom(32))), auth.auth_middleware(policy),
        ])

        def register(instance, url_prefix):
            subapp = web.Application()
            for name in dir(instance):
                method = getattr(instance, name)
                if callable(method) and getattr(method, "route", False):
                    subapp.router.add_route(method.method, method.path, method)
            app.add_subapp(url_prefix, subapp)

        self.cbpi = SimpleNamespace(
            app=app, config_folder=SimpleNamespace(configFolderPath=str(root)), config={"TEMP_UNIT": "F"},
            step=SimpleNamespace(basic_data={"name": "Installed host recipe"}, profile=[]),
            log=SimpleNamespace(logsFolderPath=str(root)), register=register,
        )
        self.extension = BrewScribeExtension(self.cbpi)
        self.client = TestClient(TestServer(app), cookie_jar=CookieJar(unsafe=True))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.day = self.extension.bridge.service.store.start_day()
        self.target = f"/brewscribe/api/days/{self.day.day_id}"
        self.body = {"entry_id": str(uuid4()), "recipe": {"name": "Installed host recipe", "steps": []}}

    async def test_other_websites_are_refused_and_csp_is_preserved_for_recipe_link_route(self):
        for headers in ({"Origin": "https://unrelated.invalid"}, {"Sec-Fetch-Site": "cross-site"}):
            response = await self.client.post(self.target + "/recipe-link", json=self.body, headers=headers)
            self.assertEqual(response.status, 403, headers)
        self.assertIsNone(self.extension.bridge.service.store.snapshot(self.day.day_id)["recipe_link"])
        response = await self.client.post(self.target + "/recipe-link", json=self.body)
        self.assertEqual(response.status, 200, await response.text())
        receipt = (await response.json())["recipe_link"]
        response = await self.client.get(self.target + f"?after_sequence={receipt['sequence']}")
        self.assertEqual((await response.json())["recipe_link"], receipt)
        del self.cbpi.step
        response = await self.client.post(self.target + "/recipe-link", json=self.body)
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["recipe_link"], receipt)
        response = await self.client.get("/brewscribe/")
        self.assertEqual(response.status, 200)
        self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    async def test_installed_manual_entry_can_link_an_idle_profile_without_a_reminder(self):
        response = await self.client.post(self.target + "/recipe-link", json=self.body)
        self.assertEqual(response.status, 200)
        link_id = (await response.json())["recipe_link"]["entry_id"]
        entry = {
            "entry_id": str(uuid4()), "kind": "note", "occurred_at": "1970-01-01T00:00:00Z",
            "source_id": "private-client", "data": {"text": "Actual note", "recipe_link_id": link_id},
        }
        response = await self.client.post(self.target + "/entries", json={"entries": [entry]})
        self.assertEqual(response.status, 200, await response.text())
        first = await response.json()
        response = await self.client.post(self.target + "/recipe-link", json={
            "entry_id": str(uuid4()), "recipe": None,
        })
        self.assertEqual(response.status, 200)
        response = await self.client.post(self.target + "/entries", json={"entries": [entry]})
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), first)
        self.assertEqual(first["entries"][0]["data"], entry["data"])
        self.assertEqual(self.extension.bridge.service.store.recipe_prompts(self.day.day_id), [])


if __name__ == "__main__":
    unittest.main()
