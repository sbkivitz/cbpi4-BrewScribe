import asyncio
import contextlib
import copy
import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cbpi4_BrewScribe.native_reminders import NativeReminders, checkpoint_plan
from cbpi4_BrewScribe.bridge import CraftBeerPiBridge


def craftbeerpi_module(error):
    """Whether an ImportError is about one of CraftBeerPi's own modules, rather than BrewScribe's or anything else."""
    return error.name == "cbpi" or (error.name or "").startswith("cbpi.")


try:
    import cbpi.api
    HOST_AVAILABLE = True
except ModuleNotFoundError:
    HOST_AVAILABLE = False

HOST_CLOCK = False
if HOST_AVAILABLE:
    try:
        # NativeReminders.start() imports this clock, which stock CraftBeerPi 4 doesn't have.
        from cbpi.api import clock  # noqa: F401
        HOST_CLOCK = True
    except ImportError as error:
        if not craftbeerpi_module(error):
            raise


def snapshot(active="rest", *, end=4600, counting=True):
    steps = [
        {"id": "in", "name": "MashIn", "type": "MashInStep", "status": "D", "props": {}, "timer": None},
        {"id": "rest", "name": "Saccharification", "type": "MashStep", "status": "A", "props": {"Timer": 60},
         "timer": {"counting": counting, "started_at": 1000, "ends_at": end if counting else None,
                   "seconds_left": 3600, "length": 3600}},
        {"id": "out", "name": "Sparge", "type": "MashStep", "status": "I", "props": {"Temp": 168}, "timer": None},
        {"id": "boil", "name": "Boil", "type": "BoilStep", "status": "I", "props": {}, "timer": None},
        {"id": "cool", "name": "Whirlpool", "type": "WhirlpoolStep", "status": "I", "props": {}, "timer": None},
    ]
    if active != "rest":
        steps[1]["status"] = "D"
        for step in steps[2:]:
            step["status"] = "A" if step["id"] == active else "I"
    return {"event": None, "at": 1000, "basic": {"name": "Private native checkpoint recipe"},
            "step_id": active, "active_id": active, "held_id": None, "steps": steps}


class PlanTests(unittest.TestCase):
    def test_end_mash_uses_actual_timer_deadline_not_configured_duration_or_heat_start(self):
        value = snapshot(counting=False)
        self.assertEqual(checkpoint_plan(value), ([], []))
        value["steps"][1]["timer"].update(counting=True, ends_at=1700, length=700, seconds_left=700)
        original = copy.deepcopy(value)
        now, later = checkpoint_plan(value)
        self.assertEqual(now, [])
        self.assertEqual(later[0][:3], (1400, "rest", 1700))
        self.assertEqual(later[0][3][0], "mash_ph_end")
        self.assertEqual(value, original)

    def test_held_transfer_sparge_last_runnings_post_boil_and_finish_have_native_actions(self):
        held = snapshot("boil")
        held.update(active_id=None, held_id="boil")
        held["steps"][3]["status"] = "I"
        keys = [item[0].split(":")[0] for item in checkpoint_plan(held)[0]]
        self.assertIn("mash_ph_end", keys)
        self.assertIn("before_boil", keys)
        sparge = snapshot("out")
        sparge["steps"][2]["timer"] = {"counting": True, "ends_at": 2200}
        now, later = checkpoint_plan(sparge)
        self.assertIn("first_runnings:out", [item[0] for item in now])
        self.assertEqual(later[0][0], 1900)
        self.assertEqual(later[0][3][0], "last_runnings:out")
        cool = snapshot("cool")
        cool["steps"][3]["status"] = "D"
        self.assertIn("after_boil:boil", [item[0] for item in checkpoint_plan(cool)[0]])
        for step in cool["steps"]:
            step["status"] = "D"
        self.assertEqual(checkpoint_plan(cool)[0][0][0], "finish")

    def test_mashin_is_not_the_fifteen_minute_alarm_and_ambiguous_activity_is_explicit(self):
        value = snapshot("in")
        value["steps"][0]["status"] = "A"
        value["steps"][1]["status"] = "I"
        self.assertEqual([item[0] for item in checkpoint_plan(value)[0]], ["strike_water:in"])
        value["steps"][1]["status"] = "A"
        with self.assertRaises(ValueError):
            checkpoint_plan(value)

    def test_strike_water_is_asked_once_from_the_first_step_that_prepares_it(self):
        # BrewStart heats the HLT and holds it until the water is moved, so the strike water is asked for then. The
        # same reminder stays up through MashIn until it's answered, and isn't asked again there.
        for first, kind in (("start", "BrewStart"), ("heat", "HeatStep")):
            with self.subTest(kind=kind):
                value = snapshot("in")
                value["steps"].insert(0, {"id": first, "name": kind, "type": kind, "status": "A", "props": {},
                                          "timer": None})
                for step in value["steps"][1:]:
                    step["status"] = "I"
                self.assertEqual([item[0] for item in checkpoint_plan(value)[0]], [f"strike_water:{first}"])
                value["steps"][0]["status"], value["steps"][1]["status"] = "D", "A"
                self.assertEqual([item[0] for item in checkpoint_plan(value)[0]], [f"strike_water:{first}"])
                value["steps"][1]["status"], value["steps"][2]["status"] = "D", "A"
                self.assertNotIn(f"strike_water:{first}", [item[0] for item in checkpoint_plan(value)[0]])

    def test_generic_timed_rest_before_an_explicit_sparge_still_gets_the_pre_end_ph_check(self):
        value = snapshot()
        value["steps"][1].update(type="WaitStep", name="Conversion hold")
        self.assertEqual(checkpoint_plan(value)[1][0][0], 4300)
        self.assertEqual(checkpoint_plan(value)[1][0][3][0], "mash_ph_end")

    def test_the_end_of_mash_ph_is_asked_for_now_once_mash_out_or_the_sparge_has_begun(self):
        # Timed before the last rest ends, it asks for the pH before mash-out; going up only once the sparge has begun,
        # it asks for it now.
        timed = checkpoint_plan(snapshot())[1][0][3][2]
        late = next(message for key, _, message in checkpoint_plan(snapshot("out"))[0] if key == "mash_ph_end")
        self.assertIn("again before mash-out or transfer", timed)
        self.assertIn("now, as mash-out or transfer has begun", late)
        self.assertNotIn("before", late)

    def test_the_last_reminder_asks_for_the_kettle_volume_and_the_og_against_the_recipes_plan(self):
        done = snapshot("cool")
        for step in done["steps"]:
            step["status"] = "D"
        cooled = "from the cooled wort going into the fermenter"
        topped_up = "in the fermenter once the top-up water is mixed in"
        for plan, take in (
            ({"og": 1.022, "top_up": False}, f"{cooled}; the recipe plans 1.022"),
            ({"og": 1.0494, "top_up": True}, f"{topped_up}; the recipe plans 1.049"),
            ({"og": None, "top_up": True}, topped_up),
            ({"og": None, "top_up": False}, cooled),
            (None, cooled),
        ):
            with self.subTest(plan=plan):
                self.assertEqual(checkpoint_plan(done, plan)[0], [(
                    "finish", "Record final volume and OG",
                    f"Before the wort leaves the kettle, read its volume. Take the OG {take}. Then finish your "
                    "BrewScribe log.")])

    def test_every_checkpoint_reminder_title_has_a_stage_for_record_on_the_page(self):
        # BrewScribe's page offers RECORD on these reminders by their title (web/alarms.js REMINDER_TARGETS).
        held = snapshot("boil")
        held.update(active_id=None, held_id="boil")
        held["steps"][3]["status"] = "I"
        sparge = snapshot("out")
        sparge["steps"][2]["timer"] = {"counting": True, "ends_at": 2200}
        cool = snapshot("cool")
        cool["steps"][3]["status"] = "D"
        done = copy.deepcopy(cool)
        for step in done["steps"]:
            step["status"] = "D"
        mash_in = snapshot("in")
        mash_in["steps"][0]["status"] = "A"
        mash_in["steps"][1]["status"] = "I"
        # The boil starting once the sparge is done: the HLT's level after the sparge, then before-boil readings.
        sparged = snapshot("boil")
        sparged["steps"][2]["status"] = "D"
        titles = set()
        for value in (held, sparge, cool, done, mash_in, sparged):
            now, later = checkpoint_plan(value)
            titles.update(title for _, title, _ in now)
            titles.update(reminder[1] for *_, reminder in later)
        page = (Path(__file__).parents[1] / "cbpi4_BrewScribe" / "web" / "alarms.js").read_text(encoding="utf-8")
        table = page.split("export const REMINDER_TARGETS", 1)[1].split("});", 1)[0]
        on_page = set(re.findall(r'^\s*"([^"]+)": Object\.freeze', table, re.M))
        self.assertEqual(len(titles), 9)
        self.assertLessEqual({"BrewScribe: " + title for title in titles}, on_page)

    def test_the_hlt_is_read_as_the_first_sparge_starts_and_once_the_last_is_done(self):
        """The sparge water's two reminders, word for word as Brew Day shows them: the level before goes up with the
        sparge, before first runnings; the level after once the sparge is done, before the before-boil readings."""
        now = checkpoint_plan(snapshot("out"))[0]
        self.assertEqual([item[0] for item in now], ["mash_ph_end", "sparge_level_before:out", "first_runnings:out"])
        self.assertEqual(now[1][1:], (
            "HLT level before the sparge", "Read the HLT's level before the sparge pump starts. BrewScribe keeps it "
            "until the level after the sparge, then saves the difference as the sparge water."))
        boil = snapshot("boil")
        boil["steps"][2]["status"] = "D"
        now = checkpoint_plan(boil)[0]
        self.assertEqual([item[0] for item in now], ["sparge_level_after:out", "before_boil:boil"])
        self.assertEqual(now[0][1:], (
            "HLT level after the sparge", "Read the HLT's level now the sparge is done. BrewScribe saves the sparge "
            "water: the level before the sparge less this one."))
        # Not before the sparge is done.
        self.assertEqual([item[0] for item in checkpoint_plan(snapshot("boil"))[0]], ["before_boil:boil"])
        # Two sparge steps: the level before with the first, the level after once the second is done.
        two = snapshot("out")
        two["steps"].insert(3, {"id": "out2", "name": "Second collection", "type": "BatchSpargeStep", "status": "I",
                                "props": {}, "timer": None})
        self.assertIn("sparge_level_before:out", [item[0] for item in checkpoint_plan(two)[0]])
        two["steps"][2]["status"], two["steps"][3]["status"] = "D", "A"
        two.update(active_id="out2", step_id="out2")
        keys = [item[0] for item in checkpoint_plan(two)[0]]
        self.assertEqual([key for key in keys if key.startswith("sparge_level")], [])
        two["steps"][3]["status"], two["steps"][4]["status"] = "D", "A"
        two.update(active_id="boil", step_id="boil")
        self.assertEqual([item[0] for item in checkpoint_plan(two)[0]], ["sparge_level_after:out2", "before_boil:boil"])
        # A recipe that ends with its sparge asks for the level after before the final volume and OG.
        ending = snapshot("out")
        del ending["steps"][3:]
        for item in ending["steps"]:
            item["status"] = "D"
        ending["active_id"] = None
        self.assertEqual([item[0] for item in checkpoint_plan(ending)[0]], ["sparge_level_after:out", "finish"])


class VirtualClock:
    def __init__(self):
        self.at = 1000
        self.waiters = []

    async def sleep_until(self, deadline):
        if deadline <= self.at:
            return
        future = asyncio.get_running_loop().create_future()
        self.waiters.append((deadline, future))
        await future

    async def advance(self, instant):
        self.at = instant
        for deadline, future in self.waiters:
            if deadline <= instant and not future.done():
                future.set_result(None)
        await asyncio.sleep(0)
        await asyncio.sleep(0)


class LifecycleRecordingTests(unittest.IsolatedAsyncioTestCase):
    async def test_short_native_transitions_are_recorded_in_order_with_original_brewing_times(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cbpi = SimpleNamespace(
                config_folder=SimpleNamespace(configFolderPath=str(root)),
                config={"TEMP_UNIT": "F"}, log=SimpleNamespace(logsFolderPath=str(root)),
            )
            bridge = CraftBeerPiBridge(cbpi)
            day = bridge.service.store.start_day()
            initial = snapshot("out")
            initial["steps"][2]["status"] = "I"
            initial["active_id"] = None
            bridge.service.observe_recipe({"basic": initial["basic"], "steps": initial["steps"]})
            first = copy.deepcopy(initial)
            first["at"] = 1000
            first["steps"][2]["status"] = "A"
            bridge._record_lifecycle("step_started", first)
            last = copy.deepcopy(first)
            last["at"] = 1000.25
            last["steps"][2]["status"] = "D"
            bridge._record_lifecycle("step_done", last)
            await bridge._event_writer
            transitions = [entry for entry in bridge.service.store.entries(day.day_id)
                           if entry.kind == "step" and entry.data.get("step", {}).get("id") == "out"]
            self.assertEqual([entry.data["step"]["status"] for entry in transitions], ["A", "D"])
            self.assertEqual([entry.data["native_observation"]["brewing_at"] for entry in transitions],
                             [1000, 1000.25])
            self.assertEqual([entry.data["native_observation"]["event"] for entry in transitions],
                             ["step_started", "step_done"])
            self.assertFalse(any(entry.kind in {"volume", "gravity", "ph", "addition"}
                                 for entry in bridge.service.store.entries(day.day_id)))


class FakeSteps:
    def __init__(self, value):
        self.value = value
        self.listeners = []
        self.start = Mock(side_effect=AssertionError("No recipe operation allowed"))
        self.next = Mock(side_effect=AssertionError("No recipe operation allowed"))
        self.reset = Mock(side_effect=AssertionError("No recipe operation allowed"))

    def add_listener(self, listener):
        if listener not in self.listeners:
            self.listeners.append(listener)

    def remove_listener(self, listener):
        self.listeners.remove(listener)

    def snapshot(self):
        return copy.deepcopy(self.value)

    def emit(self, event):
        for listener in list(self.listeners):
            listener(event, self.snapshot())


@unittest.skipUnless(HOST_AVAILABLE, "Use the existing host interpreter for native notification integration")
@unittest.skipUnless(HOST_CLOCK, "Needs a CraftBeerPi with the simulated-time clock (cbpi.api.clock)")
class NativeCheckpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "native-checkpoints.json"
        self.steps = FakeSteps(snapshot(counting=False))
        self.messages = []
        self.open = {}

        def notify(title, message, action=None, keep=False):
            identity = f"question-{len(self.messages)}"
            item = {"id": identity, "title": title, "message": message, "action": action or [], "keep": keep}
            self.messages.append(item)
            if keep:
                self.open[identity] = item
            return identity

        self.cbpi = SimpleNamespace(step=self.steps, notify=notify,
                                    notification=SimpleNamespace(retire=lambda identity: self.open.pop(identity, None)))
        self.clock = VirtualClock()
        self.native = NativeReminders(self.cbpi, self.path)
        await self.native.start()
        self.native.clock = self.clock
        self.addAsyncCleanup(self.native.stop)

    async def settle(self):
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    def retained(self):
        return [message for message in self.messages if message["keep"]]

    async def test_real_timer_start_schedules_pre_end_and_ack_does_not_control_or_record(self):
        self.assertEqual(self.retained(), [])
        self.steps.value = snapshot()
        self.steps.emit("timer_started")
        await self.settle()
        await self.clock.advance(4299)
        self.assertEqual(self.retained(), [])
        await self.clock.advance(4300)
        self.assertEqual(len(self.retained()), 1)
        question = self.retained()[0]
        self.assertIn("before mash-out or transfer", question["message"])
        before = self.steps.snapshot()
        await question["action"][0].method()
        if self.native.writer:
            await self.native.writer
        self.assertEqual(self.steps.snapshot(), before)
        self.assertEqual(self.open, {})
        self.steps.start.assert_not_called()
        self.steps.next.assert_not_called()
        self.steps.reset.assert_not_called()
        self.assertEqual(json.loads(self.path.read_text())["acknowledged"], ["mash_ph_end"])

    async def test_added_time_cancels_the_old_deadline(self):
        self.steps.value = snapshot()
        self.steps.emit("timer_started")
        await self.settle()
        self.steps.value = snapshot(end=4900)
        self.steps.emit("timer_changed")
        await self.settle()
        await self.clock.advance(4300)
        self.assertEqual(self.retained(), [])
        await self.clock.advance(4600)
        self.assertEqual(len(self.retained()), 1)

    async def test_natural_mash_to_sparge_transition_keeps_one_unanswered_ph_question(self):
        self.steps.value = snapshot()
        self.steps.emit("timer_started")
        await self.settle()
        await self.clock.advance(4300)
        question = self.retained()[0]
        self.steps.value["steps"][1]["timer"]["counting"] = False
        self.steps.emit("timer_done")
        self.steps.value["steps"][1]["status"] = "D"
        self.steps.value["active_id"] = None
        self.steps.emit("step_done")
        self.steps.value = snapshot("out")
        self.steps.emit("step_started")
        self.assertIn(question["id"], self.open)
        self.assertEqual(len([item for item in self.retained() if "before mash-out" in item["title"]]), 1)

    async def test_fixed_simulation_scales_keep_the_same_brewing_deadline(self):
        for scale in (1, 2, 60, 3600):
            with self.subTest(scale=scale):
                self.steps.emit("reset")
                self.clock = VirtualClock()
                self.native.clock = self.clock
                self.steps.value = snapshot(end=1600)
                self.steps.emit("timer_started")
                await self.settle()
                before = len(self.retained())
                await self.clock.advance(1000 + (299 / scale) * scale)
                self.assertEqual(len(self.retained()), before)
                await self.clock.advance(1000 + (300 / scale) * scale)
                self.assertEqual(len(self.retained()), before + 1)

    async def test_stop_reset_and_profile_replacement_cancel_stale_waits(self):
        for event in ("stopped", "timer_stopped", "reset", "loaded"):
            self.steps.value = snapshot()
            self.steps.emit("timer_started")
            await self.settle()
            self.steps.emit(event)
            await self.clock.advance(4500)
            self.assertEqual(self.open, {})
            self.clock.at = 1000

    async def test_stop_failure_and_start_keep_a_prompt_up_without_asking_it_again(self):
        self.steps.value = snapshot()
        self.steps.emit("timer_started")
        await self.settle()
        await self.clock.advance(4300)
        question = self.retained()[0]
        for halt, status in (("stopped", "S"), ("step_failed", "E")):
            self.steps.value = snapshot(counting=False)
            self.steps.emit("timer_stopped")
            self.steps.value["steps"][1]["status"] = status
            self.steps.value["active_id"] = None
            self.steps.emit(halt)
            self.steps.emit("timer_changed")
            self.assertEqual(list(self.open), [question["id"]])
            # START resumes the rest a moment before its timer counts again.
            self.steps.value = snapshot(counting=False)
            self.steps.emit("step_started")
            self.assertEqual(list(self.open), [question["id"]])
            self.steps.value = snapshot(end=5000)
            self.steps.emit("timer_started")
            await self.settle()
            await self.clock.advance(4800)
            self.assertEqual(list(self.open), [question["id"]])
        self.assertEqual(self.retained(), [question])
        boil = snapshot("boil")
        boil["steps"][2]["status"] = "D"
        self.steps.value = boil
        self.steps.emit("step_started")
        self.assertEqual([item["title"] for item in self.open.values()],
                         ["BrewScribe: HLT level after the sparge", "BrewScribe: Record before-boil readings"])

    async def test_initial_finished_recipe_is_not_replayed_as_new_work(self):
        await self.native.stop()
        self.path.unlink(missing_ok=True)
        for step in self.steps.value["steps"]:
            step["status"] = "D"
        self.steps.value["active_id"] = None
        fresh = NativeReminders(self.cbpi, self.path)
        await fresh.start()
        self.addAsyncCleanup(fresh.stop)
        self.assertEqual(self.retained(), [])

    async def test_the_last_reminder_reads_the_open_brews_plan_once_every_step_is_done(self):
        await self.native.stop()
        failure = Mock(side_effect=OSError("private test failure"))
        for plan, planned in ((lambda: {"og": 1.049, "top_up": False}, "; the recipe plans 1.049."), (failure, ".")):
            with self.subTest(planned=planned):
                self.path.unlink(missing_ok=True)
                self.messages.clear()
                self.open.clear()
                calls = Mock(side_effect=plan)
                self.steps.value = snapshot()
                native = NativeReminders(self.cbpi, self.path, plan=calls)
                await native.start()
                self.steps.value = snapshot("cool")
                self.steps.value["steps"][3]["status"] = "D"
                self.steps.emit("step_started")
                calls.assert_not_called()
                for step in self.steps.value["steps"]:
                    step["status"] = "D"
                self.steps.value["active_id"] = None
                # Without the plan the reminder still goes up, without the planned OG
                with (self.assertLogs("cbpi4_BrewScribe.native_reminders", level="ERROR") if plan is failure
                      else contextlib.nullcontext()):
                    self.steps.emit("step_done")
                self.steps.emit("timer_changed")
                last = [item for item in self.open.values() if item["title"] == "BrewScribe: Record final volume and OG"]
                self.assertEqual(len(last), 1)
                self.assertTrue(last[0]["message"].endswith(f"going into the fermenter{planned} Then finish your "
                                                            "BrewScribe log."))
                # Asked once: the reminder already up isn't worked out again
                self.assertEqual(calls.call_count, 1)
                await native.stop()

    async def test_ack_survives_plugin_restart_and_reset_allows_a_new_brew(self):
        self.steps.value = snapshot("out")
        self.steps.emit("step_started")
        # Check mash pH before mash-out, missed; the HLT's level before the sparge; first runnings.
        self.assertEqual(len(self.open), 3)
        for question in list(self.open.values()):
            await question["action"][0].method()
        if self.native.writer:
            await self.native.writer
        await self.native.stop()
        restarted = NativeReminders(self.cbpi, self.path)
        await restarted.start()
        self.addAsyncCleanup(restarted.stop)
        self.assertEqual(self.open, {})
        self.steps.emit("reset")
        self.steps.emit("step_started")
        self.assertEqual(len(self.open), 3)

    async def test_saved_remaining_time_is_used_after_restart_not_the_full_rest(self):
        self.steps.value = snapshot(end=1500)
        self.steps.value["steps"][1]["timer"].update(length=500, seconds_left=500)
        self.steps.emit("timer_started")
        await self.settle()
        await self.clock.advance(1199)
        self.assertEqual(self.retained(), [])
        await self.clock.advance(1200)
        self.assertEqual(len(self.retained()), 1)

    async def test_failed_scope_save_does_not_cancel_the_live_deadline(self):
        with patch("cbpi4_BrewScribe.native_reminders._atomic_json", side_effect=OSError("private test failure")):
            self.steps.emit("reset")
            self.steps.value = snapshot()
            self.steps.emit("timer_started")
            await self.settle()
            if self.native.writer:
                await self.native.writer
        self.assertIsNotNone(self.native.error)
        await self.clock.advance(4300)
        self.assertEqual(len(self.retained()), 1)

    async def test_stale_acknowledgement_does_not_dismiss_the_next_brew(self):
        self.steps.value = snapshot("out")
        self.steps.emit("step_started")
        old = next(iter(self.open.values()))
        self.steps.emit("reset")
        self.steps.emit("step_started")
        current = set(self.open)
        await old["action"][0].method()
        self.assertEqual(set(self.open), current)
        self.assertEqual(self.native.state["acknowledged"], [])

    async def test_durable_native_mashin_run_identity_prevents_reusing_an_old_ack(self):
        run = {"id": "native-old-run"}
        self.steps.mash_ph_reminder_status = lambda: {"run_id": run["id"]}
        self.steps.value = snapshot()
        self.steps.emit("timer_started")
        await self.settle()
        await self.clock.advance(4300)
        question = self.retained()[-1]
        await question["action"][0].method()
        if self.native.writer:
            await self.native.writer
        old_scope = self.native.state["scope"]
        run["id"] = "native-new-run"
        self.clock.at = 1000
        self.steps.emit("timer_started")
        await self.settle()
        self.assertNotEqual(self.native.state["scope"], old_scope)
        self.assertEqual(self.native.state["acknowledged"], [])
        await self.clock.advance(4300)
        self.assertEqual(len(self.retained()), 2)

    async def test_recipe_property_edit_in_the_same_native_run_does_not_rearm_an_ack(self):
        self.steps.mash_ph_reminder_status = lambda: {"run_id": "same-native-run"}
        self.steps.value = snapshot()
        self.steps.emit("timer_started")
        await self.settle()
        await self.clock.advance(4300)
        question = self.retained()[-1]
        await question["action"][0].method()
        scope = self.native.state["scope"]
        self.steps.value["steps"][3]["props"]["Hop_1_text"] = "2 oz Citra"
        self.steps.emit("timer_changed")
        await self.settle()
        await self.clock.advance(4500)
        self.assertEqual(self.native.state["scope"], scope)
        self.assertEqual(len(self.retained()), 1)

    async def test_a_setting_changed_while_the_recipe_is_brewed_does_not_rearm_an_ack_without_a_native_run(self):
        self.steps.value = snapshot()
        self.steps.emit("timer_started")
        await self.settle()
        await self.clock.advance(4300)
        question = self.retained()[-1]
        await question["action"][0].method()
        scope = self.native.state["scope"]
        # As Brew Day's strike box changes a temperature while the rest runs
        self.steps.value["steps"][2]["props"]["Temp"] = 170
        self.steps.emit("timer_changed")
        await self.settle()
        await self.clock.advance(4500)
        self.assertEqual(self.native.state["scope"], scope)
        self.assertEqual(len(self.retained()), 1)

    async def test_separate_batch_sparge_steps_get_separate_first_runnings_prompts(self):
        self.steps.mash_ph_reminder_status = lambda: {"run_id": "same-native-run"}
        self.steps.value = snapshot("out")
        self.steps.emit("step_started")
        for question in list(self.open.values()):
            await question["action"][0].method()
        self.steps.value["steps"][2]["status"] = "D"
        self.steps.value["steps"].insert(3, {"id": "out2", "name": "Second collection",
            "type": "BatchSpargeStep", "status": "A", "props": {}, "timer": None})
        self.steps.value["active_id"] = "out2"
        self.steps.emit("step_started")
        self.assertEqual(len(self.open), 1)
        self.assertIn("first runnings", next(iter(self.open.values()))["title"])

    async def test_ambiguous_snapshot_is_explicit_and_recovers_on_a_valid_event(self):
        self.steps.value = snapshot()
        self.steps.value["steps"][2]["status"] = "A"
        self.steps.emit("step_started")
        self.assertIsNotNone(self.native.error)
        self.assertEqual(self.open, {})
        self.steps.value = snapshot()
        self.steps.emit("timer_started")
        self.assertIsNone(self.native.error)

    async def test_failed_storage_warns_and_does_not_invent_saved_measurements(self):
        with patch("cbpi4_BrewScribe.native_reminders._atomic_json", side_effect=OSError("private test failure")):
            self.steps.value = snapshot("out")
            self.steps.emit("step_started")
            if self.native.writer:
                await self.native.writer
        self.assertIsNotNone(self.native.error)
        self.assertTrue(any("couldn't save your OK" in message["message"] for message in self.messages))
        self.assertEqual(len(self.open), 3)
        self.steps.value["steps"][2]["status"] = "S"
        self.steps.emit("stopped")
        if self.native.writer:
            await self.native.writer
        self.assertIsNone(self.native.error)

    async def test_unsupported_hook_fails_explicitly_without_guessing_a_browser_timer(self):
        native = NativeReminders(SimpleNamespace(step=SimpleNamespace(), notify=self.cbpi.notify), self.path)
        await native.start()
        self.assertIsNotNone(native.error)
        self.assertFalse(native.started)
        self.assertEqual(native.waits, [])
