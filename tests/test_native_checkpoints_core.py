"""BrewScribe's checkpoint questions, driven by the real CraftBeerPi step controller.

The other native checkpoint tests feed NativeReminders hand-made snapshots.
These run the host's own StepController and Timer on its virtual brewing clock
(cbpi.api.clock), which jumps to each deadline, so every time checked here is
exact. Only the parts of the server the step controller touches are faked. The
rests are the host's WaitStep, registered under the type names CraftBeerPi's
importer gives imported steps.

Skipped, saying what is missing, on a CraftBeerPi without the step listener
hook (StepController's add_listener, remove_listener and snapshot) or the
simulated-time clock (cbpi.api.clock), such as stock CraftBeerPi 4.
"""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from cbpi4_BrewScribe.native_reminders import NativeReminders


def craftbeerpi_module(error):
    """Whether an ImportError is about one of CraftBeerPi's own modules, rather than BrewScribe's or anything else."""
    return error.name == "cbpi" or (error.name or "").startswith("cbpi.")


HOST_AVAILABLE = HOST_HOOK = HOST_CLOCK = False
try:
    from cbpi.api.step import StepState
    from cbpi.api.timer import Timer
    from cbpi.controller.step_controller import StepController
    from cbpi.extension.mashstep import WaitStep
    HOST_AVAILABLE = True
    HOST_HOOK = all(hasattr(StepController, name) for name in ("add_listener", "remove_listener", "snapshot"))
    # Stock CraftBeerPi 4 has neither the step listener hook nor this clock.
    from cbpi.api import clock
    HOST_CLOCK = True
except ImportError as error:
    if not craftbeerpi_module(error):
        raise


def host_shortfall():
    """Why these tests can't run with the CraftBeerPi on the path, or "" when they can."""
    if not HOST_AVAILABLE:
        return "Use the existing CraftBeerPi interpreter for host integration tests"
    needs = [need for need, present in (
        ("the step listener hook (StepController.add_listener, remove_listener and snapshot)", HOST_HOOK),
        ("the simulated-time clock (cbpi.api.clock)", HOST_CLOCK),
    ) if not present]
    return "Needs a CraftBeerPi with " + " and ".join(needs) if needs else ""


HOST_SHORTFALL = host_shortfall()

PH_TITLE = "BrewScribe: Check mash pH before mash-out"
RECIPE = [
    {"id": "sacch", "name": "Saccharification", "type": "MashStep", "props": {"Timer": 40}},
    {"id": "out", "name": "Mash Out", "type": "MashStep", "props": {"Timer": 10}},
    {"id": "boil", "name": "Boil Step", "type": "BoilStep", "props": {"Timer": 60}},
]


def step_types():
    class Rest(WaitStep):
        """A timed rest, counting brewing time on the host's Timer."""

    class Boil(WaitStep):
        """Waits for the brewer before it starts, as the host's BoilStep does."""

        def wait_for_brewer(self):
            return ("Move the wort to the boil kettle first.", "Start the boil")

    return {"MashStep": Rest, "BoilStep": Boil}


class Host:
    """The parts of a CraftBeerPi server the step controller and BrewScribe use."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.notes = []
        self.open = {}
        self.config_folder = SimpleNamespace(get_file_path=lambda name: str(self.folder / name))
        self.app = SimpleNamespace(on_cleanup=[], on_startup=[])
        self.ws = SimpleNamespace(send=lambda *args, **kwargs: None)
        self.sensor = SimpleNamespace(data=[])
        self.notification = SimpleNamespace(retire=self.retire)

    def notify(self, title, message, type=None, action=None, keep=False):
        identity = "note-%d" % len(self.notes)
        note = {"id": identity, "title": title, "message": message, "action": list(action or []),
                "keep": keep, "at": clock.now()}
        self.notes.append(note)
        if keep:
            self.open[identity] = note
        return identity

    def retire(self, identity):
        return self.open.pop(identity, None) is not None

    def push_update(self, *args, **kwargs):
        pass


async def settle():
    for _ in range(20):
        await asyncio.sleep(0)


@unittest.skipIf(HOST_SHORTFALL, HOST_SHORTFALL)
class RealHostCheckpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.virtual = clock.VirtualTimeSource()
        previous = clock.set_source(self.virtual)
        self.addCleanup(clock.set_source, previous)
        # How often a countdown is redrawn, not when it ends (Timer docs): a
        # brewing minute instead of a second keeps every deadline exact and
        # the run sixty times shorter.
        interval = Timer.UPDATE_INTERVAL
        Timer.UPDATE_INTERVAL = 60.0
        self.addCleanup(setattr, Timer, "UPDATE_INTERVAL", interval)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        (self.folder / "step_data.json").write_text(json.dumps({
            "basic": {"name": "Real host checkpoint recipe", "author": "BrewScribe tests"},
            "steps": [dict(status="I", **step) for step in RECIPE],
        }), encoding="utf-8")
        self.host = Host(self.folder)
        self.steps = StepController(self.host)
        self.host.step = self.steps
        self.steps.types = {name: {"class": cls, "name": name, "properties": [], "actions": []}
                            for name, cls in step_types().items()}
        self.steps.load()
        self.native = NativeReminders(self.host, self.folder / "native-checkpoints.json")
        await self.native.start()
        self.addAsyncCleanup(self.stop)
        self.assertTrue(self.native.started, self.native.error)
        self.t0 = clock.now()

    async def stop(self):
        if self.steps.find_by_status(StepState.ACTIVE) is not None:
            await self.steps.stop()
        await self.native.stop()
        await settle()

    async def until(self, seconds):
        """Let the brewing clock run to `seconds` after the test began.

        One deadline at a time, letting the host finish what each one starts.
        VirtualTimeSource.run moves on after two turns of the event loop, and
        a rest ending takes the host more turns than that to start the next
        step - which on a real clock takes microseconds, not brewing time.
        """
        target = self.t0 + seconds
        marker = asyncio.ensure_future(clock.sleep_until(target))
        await settle()
        while not marker.done():
            await self.virtual.run(until=target, max_steps=1)
            await settle()

    def questions(self, title=None):
        return [note for note in self.host.notes if note["title"].startswith("BrewScribe: ")
                and (title is None or note["title"] == title)]

    def brew(self):
        return [(step.id, step.status.value, json.dumps(step.props.to_dict(), sort_keys=True))
                for step in self.steps.profile]

    async def test_question_comes_five_brewing_minutes_before_the_real_rest_ends(self):
        await self.steps.start()
        await settle()
        await self.until(2099)
        self.assertEqual(self.questions(), [])
        await self.until(2100)
        asked = self.questions()
        self.assertEqual([note["title"] for note in asked], [PH_TITLE])
        self.assertEqual(asked[0]["at"], self.t0 + 2100)
        self.assertTrue(asked[0]["keep"])
        self.assertIn("before mash-out or transfer", asked[0]["message"])

    async def test_added_time_moves_the_question_with_the_rest(self):
        await self.steps.start()
        await settle()
        await self.until(600)
        await self.steps.find_by_id("sacch").instance.timer.add(300)
        await settle()
        await self.until(2100)
        self.assertEqual(self.questions(), [])
        await self.until(2400)
        self.assertEqual([note["at"] for note in self.questions(PH_TITLE)], [self.t0 + 2400])

    async def test_a_stopped_rest_asks_nothing_until_it_counts_again(self):
        await self.steps.start()
        await settle()
        await self.until(600)
        await self.steps.stop()
        await settle()
        await self.until(5000)
        self.assertEqual(self.questions(), [])
        await self.steps.start()
        await settle()
        # 1800 brewing seconds were left at the stop: the rest now ends at 6800.
        await self.until(6499)
        self.assertEqual(self.questions(), [])
        await self.until(6500)
        self.assertEqual([note["at"] for note in self.questions(PH_TITLE)], [self.t0 + 6500])

    async def test_ok_changes_nothing_in_the_brew_and_is_not_asked_again_at_mash_out(self):
        await self.steps.start()
        await settle()
        await self.until(2100)
        question = self.questions(PH_TITLE)[0]
        before = self.brew()
        await question["action"][0].method()
        await settle()
        if self.native.writer is not None:
            await self.native.writer
        self.assertEqual(self.brew(), before)
        self.assertNotIn(question["id"], self.host.open)
        saved = json.loads((self.folder / "native-checkpoints.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["acknowledged"], ["mash_ph_end"])
        await self.until(2400)
        self.assertEqual(self.steps.find_by_id("out").status, StepState.ACTIVE)
        self.assertEqual(len(self.questions(PH_TITLE)), 1)

    async def test_unanswered_question_stays_once_through_mash_out_and_the_boil_hold(self):
        await self.steps.start()
        await settle()
        await self.until(3000)
        self.assertIsNone(self.steps.find_by_status(StepState.ACTIVE))
        self.assertEqual(self.steps._held_step_id, "boil")
        asked = self.questions(PH_TITLE)
        self.assertEqual(len(asked), 1)
        self.assertIn(asked[0]["id"], self.host.open)
        self.assertEqual(len(self.questions("BrewScribe: Record before-boil readings")), 1)

    async def test_stop_start_and_next_keep_the_one_question_up(self):
        await self.steps.start()
        await settle()
        await self.until(2100)
        question = self.questions(PH_TITLE)[0]
        await self.steps.stop()
        await settle()
        await self.until(2700)
        self.assertIn(question["id"], self.host.open)
        # 300 brewing seconds were left at the stop, so the question is due again at once.
        await self.steps.start()
        await settle()
        await self.until(2800)
        await self.steps.next()
        await settle()
        self.assertEqual(self.steps.find_by_id("out").status, StepState.ACTIVE)
        self.assertEqual(self.questions(PH_TITLE), [question])
        self.assertIn(question["id"], self.host.open)

    async def test_reset_takes_the_question_down_and_the_next_brew_asks_again(self):
        await self.steps.start()
        await settle()
        await self.until(2100)
        first = self.questions(PH_TITLE)[0]
        await self.steps.stop()
        await settle()
        await self.steps.reset_all()
        await settle()
        self.assertNotIn(first["id"], self.host.open)
        restarted = clock.now() - self.t0
        await self.steps.start()
        await settle()
        await self.until(restarted + 2100)
        asked = self.questions(PH_TITLE)
        self.assertEqual(len(asked), 2)
        self.assertEqual(asked[1]["at"], self.t0 + restarted + 2100)
        self.assertIn(asked[1]["id"], self.host.open)


if __name__ == "__main__":
    unittest.main()
