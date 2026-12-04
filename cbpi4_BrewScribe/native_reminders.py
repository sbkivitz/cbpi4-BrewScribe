"""Read-only native checkpoint prompts driven by real brewing lifecycle events."""

import asyncio
import hashlib
import json
import logging
import math
from uuid import UUID, uuid4

from .recipes import recipe_identity, recipe_state, step_phase
from .summary import _atomic_json

logger = logging.getLogger(__name__)
END_MASH_LEAD_SECONDS = 300
PERSISTENCE_ERROR = ("BrewScribe couldn't save your OK, so the reminder may come back after a restart. Your readings "
                     "are unchanged.")
SOURCE_ERROR = "BrewScribe can't follow the recipe's steps right now, so its reminders are down. Use BrewScribe's page."
SCHEDULED_ERROR = "A timed BrewScribe reminder couldn't appear. Check BrewScribe's page."
FINISH_KEY = "finish"
FINISH_TITLE = "Record final volume and OG"
# The steps that prepare the strike water before the first mash rest: BrewStart heats the HLT and holds it until the
# water is moved (Ready by), a HeatStep heats it, and MashIn heats it in the mash tun.
STRIKE_WATER_STEPS = frozenset({"BrewStart", "HeatStep", "MashInStep"})
# The sparge water's two reminders, word for word as Brew Day's mockup shows them: the HLT's level as the first sparge
# step starts, which BrewScribe keeps, and its level once the last one is done, which saves the sparge water.
SPARGE_BEFORE = ("HLT level before the sparge", "Read the HLT's level before the sparge pump starts. BrewScribe keeps "
                 "it until the level after the sparge, then saves the difference as the sparge water.")
SPARGE_AFTER = ("HLT level after the sparge", "Read the HLT's level now the sparge is done. BrewScribe saves the sparge "
                "water: the level before the sparge less this one.")


def finish_message(plan=None):
    """The last reminder's words, from the open brew's recipe plan ({"og", "top_up"}, or None). It goes up while the
    wort is still in the kettle, the last moment its volume can be read, and gives the planned OG to read the OG
    against. Top-up water dilutes the wort, and the planned OG counts it, so then the OG is taken once it's mixed in."""
    plan = plan if isinstance(plan, dict) else {}
    where = ("in the fermenter once the top-up water is mixed in" if plan.get("top_up") is True
             else "from the cooled wort going into the fermenter")
    og = plan.get("og")
    planned = (f"; the recipe plans {og:.3f}"
               if isinstance(og, (int, float)) and not isinstance(og, bool) and math.isfinite(og) else "")
    return (f"Before the wort leaves the kettle, read its volume. Take the OG {where}{planned}. Then finish your "
            "BrewScribe log.")


def checkpoint_plan(snapshot, plan=None):
    """Return immediate prompts and deadlines on the host's brewing clock."""
    now, later, _ = _checkpoints(snapshot, plan)
    return now, later


def _checkpoints(snapshot, plan=None):
    """checkpoint_plan, plus the keys of the current step's timed prompts.

    Those keys don't wait for the timer: CraftBeerPi resumes a rest a moment
    before its timer counts again, and a prompt already up must stay up then.
    plan is the open brew's recipe plan, for the last reminder's words.
    """
    if not isinstance(snapshot, dict):
        raise ValueError("Invalid native lifecycle snapshot")
    steps = snapshot.get("steps", [])
    active = [step for step in steps if step.get("status") == "A"]
    if len(active) > 1:
        raise ValueError("Multiple active steps prevent safe checkpoint reminders")
    if not steps:
        return [], [], set()
    now = []
    later = []
    # The sparge steps, before any boil: the HLT is read as the first starts and once the last is done.
    boil_at = next((index for index, step in enumerate(steps) if step["type"] == "BoilStep"), len(steps))
    sparges = [index for index, step in enumerate(steps[:boil_at]) if step_phase(step) == "sparge"]
    sparge_after = ("sparge_level_after:" + steps[sparges[-1]]["id"], *SPARGE_AFTER) if sparges else None
    if all(step.get("status") == "D" for step in steps):
        # A recipe that ends with its sparge asks for the HLT's level after it before the final volume and OG.
        done_sparge = [sparge_after] if sparges and sparges[-1] == len(steps) - 1 else []
        return [*done_sparge, (FINISH_KEY, FINISH_TITLE, finish_message(plan))], [], set()
    current = active[0] if active else next((step for step in steps if step["id"] == snapshot.get("held_id")), None)
    if current is None:
        return [], [], set()
    position = next(index for index, step in enumerate(steps) if step["id"] == current["id"])
    before = steps[:position]
    after_boil = any(step["type"] == "BoilStep" and step["status"] == "D" for step in before)
    phase = step_phase(current) if not after_boil else None
    mash_end = ("mash_ph_end", "Check mash pH before mash-out",
                "Check the mash pH again before mash-out or transfer. Cool a separate sample and record its "
                "temperature.")
    rests = [step for step in steps if step["type"] == "MashStep" and step_phase(step) is None]
    if phase in {"mash_out", "sparge"} or (
            current["id"] == snapshot.get("held_id") and current["type"] == "BoilStep"
            and any(step["status"] == "D" for step in rests)):
        # Mash-out, the sparge or the boil's hold has begun, so unless it's up already it asks for the pH now.
        now.append((mash_end[0], mash_end[1],
                    "Check the mash pH now, as mash-out or transfer has begun. Cool a separate sample and record its "
                    "temperature."))
    if sparges and position == sparges[-1] + 1 and steps[sparges[-1]]["status"] == "D":
        now.append(sparge_after)
    if phase == "sparge":
        if sparges and position == sparges[0]:
            now.append(("sparge_level_before:" + current["id"], *SPARGE_BEFORE))
        now.append(("first_runnings:" + current["id"], "Check first runnings",
                    "Once wort flows into the boil kettle, sample the stream coming in. The last runnings reminder "
                    "comes only if the sparge timer is running."))
    elif current["type"] in STRIKE_WATER_STEPS and not any(step["type"] == "MashStep" for step in before):
        # One reminder for the strike water, from the first step that prepares it: it stays up through the later ones
        # until it's answered, and once answered it isn't asked again.
        first = next(step for step in steps if step["type"] in STRIKE_WATER_STEPS)
        now.append(("strike_water:" + first["id"], "Record strike water",
                    "Once the HLT is filled, record all the water in it, not just the strike. Read it before any goes "
                    "to the mash tun."))
    elif current["type"] == "BoilStep":
        now.append(("before_boil:" + current["id"], "Record before-boil readings",
                    "Record the kettle's volume and gravity before it reaches a rolling boil. If it's already boiling, "
                    "record them now. Record each addition as you make it."))
    elif after_boil:
        boil = next(step for step in reversed(before) if step["type"] == "BoilStep" and step["status"] == "D")
        now.append(("after_boil:" + boil["id"], "Record after-boil readings",
                    "Record the after-boil volume, gravity and any pH you take, each sample with its own "
                    "temperature."))
    timed = []
    next_phase = step_phase(steps[position + 1]) if position + 1 < len(steps) else None
    before_known_exit = phase is None and next_phase in {"mash_out", "sparge"}
    if not after_boil and ((rests and current["id"] == rests[-1]["id"]) or before_known_exit):
        timed.append(mash_end)
    if phase == "sparge":
        timed.append(("last_runnings:" + current["id"], "Check last runnings",
                      "Sample the stream coming in, not the kettle, while you can still decide whether to keep "
                      "collecting."))
    timer = current.get("timer")
    if current.get("status") == "A" and isinstance(timer, dict) and timer.get("counting") is True:
        end = timer.get("ends_at")
        try:
            valid_end = not isinstance(end, bool) and isinstance(end, (int, float)) and math.isfinite(end)
        except OverflowError as error:
            raise ValueError("The host supplied an out-of-range brewing-clock deadline") from error
        if not valid_end:
            raise ValueError("The host supplied an invalid brewing-clock deadline")
        later.extend((end - END_MASH_LEAD_SECONDS, current["id"], end, reminder) for reminder in timed)
    return now, later, {reminder[0] for reminder in timed}


class NativeReminders:
    def __init__(self, cbpi, path, plan=None):
        self.cbpi = cbpi
        self.path = path
        # Returns the open brew's recipe plan, or None; called only when the last reminder is about to go up
        self.plan = plan
        self.error = None
        self.state = None
        self.snapshot = None
        self.handles = {}
        self.waits = []
        self.writer = None
        self.dirty = False
        self.started = False
        self.clock = None
        self.write_failed = False

    async def start(self):
        if self.started:
            return
        controller = self.cbpi.step
        if not all(callable(getattr(controller, name, None)) for name in ("add_listener", "remove_listener", "snapshot")):
            self._failure("This CraftBeerPi version can't show all of BrewScribe's reminders. Use BrewScribe's page "
                          "until it's updated.")
            return
        if not callable(getattr(self.cbpi, "notify", None)) or not callable(getattr(getattr(self.cbpi, "notification", None), "retire", None)):
            self._failure("This CraftBeerPi version can't show BrewScribe's reminders. Use BrewScribe's page instead.")
            return
        from cbpi.api import clock
        self.clock = clock
        try:
            if self.path.exists():
                state = json.loads(await asyncio.to_thread(self.path.read_text, encoding="utf-8"))
                if (not isinstance(state, dict) or type(state.get("version")) is not int or state["version"] != 1
                        or not isinstance(state.get("profile"), str)
                        or len(state["profile"]) != 64
                        or any(char not in "0123456789abcdef" for char in state["profile"])
                        or not isinstance(state.get("scope"), str)
                        or not isinstance(state.get("statuses"), dict)
                        or not isinstance(state.get("acknowledged"), list)
                        or len(state["acknowledged"]) > 4096
                        or any(not isinstance(key, str) or len(key) > 256 for key in state["acknowledged"])
                        or any(not isinstance(key, str) or value not in {"I", "A", "S", "D", "E"}
                               for key, value in state["statuses"].items())):
                    raise ValueError("Invalid saved native checkpoint state")
                UUID(state["scope"])
                self.state = state
            controller.add_listener(self.on_event)
            self.started = True
            self.on_event(None, controller.snapshot())
        except (OSError, ValueError, TypeError):
            logger.exception("Could not start native BrewScribe checkpoint reminders")
            if self.started:
                controller.remove_listener(self.on_event)
                self.started = False
            self._failure("BrewScribe's reminders couldn't start. CraftBeerPi's log says why. Your readings are "
                          "unchanged.")

    def _failure(self, message):
        if self.error != message:
            logger.error(message)
            self.error = message
            notify = getattr(self.cbpi, "notify", None)
            if callable(notify):
                try:
                    notify("BrewScribe reminder warning", message)
                except (OSError, ValueError, TypeError):
                    logger.exception("Could not display the native checkpoint failure warning")

    def _cancel_waits(self):
        for task in self.waits:
            task.cancel()
        self.waits = []

    def _retire(self, key):
        identity = self.handles.pop(key, None)
        if identity:
            self.cbpi.notification.retire(identity)

    def _save(self):
        self.dirty = True
        if self.writer is None or self.writer.done():
            self.writer = asyncio.create_task(self._write())

    async def _write(self):
        while self.dirty:
            self.dirty = False
            captured = json.loads(json.dumps(self.state, allow_nan=False))
            try:
                await asyncio.to_thread(_atomic_json, self.path, captured)
            except (OSError, ValueError):
                self.write_failed = True
                logger.exception("Could not persist native BrewScribe checkpoint acknowledgements")
                self._failure(PERSISTENCE_ERROR)
                return
            if self.write_failed:
                self.write_failed = False
                if self.error == PERSISTENCE_ERROR:
                    self.error = None
                logger.info("Native BrewScribe checkpoint storage recovered")

    def _show(self, reminder):
        key, title, message = reminder
        if key in self.state["acknowledged"] or key in self.handles:
            return
        from cbpi.api.dataclasses import NotificationAction
        scope = self.state["scope"]

        async def acknowledge():
            if not self.state or self.state["scope"] != scope:
                logger.info("Ignored a stale BrewScribe checkpoint acknowledgement")
                return
            if key not in self.state["acknowledged"]:
                self.state["acknowledged"].append(key)
                self._save()
            self._retire(key)

        identity = self.cbpi.notify("BrewScribe: " + title, message,
                                    action=[NotificationAction("OK", acknowledge)], keep=True)
        if not isinstance(identity, str) or not identity:
            raise ValueError("CraftBeerPi did not identify its retained checkpoint notification")
        self.handles[key] = identity

    async def _wait(self, deadline, step_id, end, reminder, scope):
        try:
            await self.clock.sleep_until(deadline)
            if not self.started or not self.state or self.state["scope"] != scope:
                return
            current = self.cbpi.step.snapshot()
            step = next((item for item in current["steps"] if item["id"] == step_id), None)
            timer = step and step.get("timer")
            if timer is not None and not isinstance(timer, dict):
                raise ValueError("The host supplied invalid current timer state")
            if (not step or step["status"] != "A" or not timer or timer.get("counting") is not True
                    or timer.get("ends_at") != end):
                return
            self._show(reminder)
            if self.error == SCHEDULED_ERROR:
                self.error = None
                logger.info("Scheduled native BrewScribe checkpoints recovered")
        except asyncio.CancelledError:
            return
        except (OSError, ValueError, TypeError, KeyError):
            logger.exception("Could not deliver a scheduled native BrewScribe checkpoint")
            self._failure(SCHEDULED_ERROR)

    def _recipe_plan(self):
        """The open brew's recipe plan for the last reminder. Reading it never stops the reminder: without it, the
        reminder goes up without the planned OG."""
        if self.plan is None:
            return None
        try:
            return self.plan()
        except Exception:  # Any failure means the same: the reminder has no planned OG.
            logger.exception("Could not read the recipe plan for the last BrewScribe reminder")
            return None

    def on_event(self, event, snapshot):
        self._cancel_waits()
        try:
            if not isinstance(snapshot, dict):
                raise ValueError("Invalid native lifecycle snapshot")
            if event is None and not snapshot.get("steps"):
                self.snapshot = snapshot
                return
            unobserved_complete = event is None and self.state is None and snapshot.get("steps") and all(
                step.get("status") == "D" for step in snapshot["steps"])
            status_reader = getattr(self.cbpi.step, "mash_ph_reminder_status", None)
            mash_run_id = status_reader().get("run_id") if callable(status_reader) else None
            if mash_run_id is not None and (not isinstance(mash_run_id, str) or not mash_run_id or len(mash_run_id) > 128):
                raise ValueError("Invalid native mash-in run identity")
            recipe = recipe_state({"basic": snapshot["basic"], "steps": snapshot["steps"]})
            # A setting changed while the recipe is brewed leaves it the same recipe: what was answered stays so.
            profile = hashlib.sha256(json.dumps(recipe_identity(recipe), sort_keys=True).encode()).hexdigest()
            statuses = {step["id"]: step["status"] for step in recipe["steps"]}
            all_initial = bool(statuses) and all(status == "I" for status in statuses.values())
            was_used = self.state and any(status != "I" for status in self.state["statuses"].values())
            same_mash_run = self.state and mash_run_id is not None and self.state.get("mash_run_id") == mash_run_id
            if (self.state is None or (self.state["profile"] != profile and not same_mash_run) or event in {"reset", "loaded"}
                    or all_initial and was_used
                    or mash_run_id is not None and self.state.get("mash_run_id") is not None
                    and self.state["mash_run_id"] != mash_run_id):
                for key in list(self.handles):
                    self._retire(key)
                self.state = {"version": 1, "profile": profile, "scope": str(uuid4()),
                              "mash_run_id": mash_run_id, "statuses": statuses, "acknowledged": []}
                self._save()
            elif self.state["statuses"] != statuses:
                self.state["statuses"] = statuses
                self._save()
            if self.state["profile"] != profile:
                self.state["profile"] = profile
                self._save()
            if mash_run_id is not None and self.state.get("mash_run_id") is None:
                self.state["mash_run_id"] = mash_run_id
                self._save()
            self.snapshot = snapshot
            if unobserved_complete or event in {"reset", "loaded"}:
                return
            # A prompt stays up until it's answered. Taking it down at STOP, or
            # when a step fails, would only mean asking it again at START: another
            # "no longer needed" line, another prompt and another beep.
            if event in {"stopped", "timer_stopped", "step_failed"}:
                return
            steps = snapshot["steps"]
            finished = all(step["status"] == "D" for step in steps)
            if event in {"timer_done", "step_done"} and not finished:
                return
            # Stopped, failed or between steps: keep what's up and ask nothing new.
            if not finished and not any(step["status"] == "A" or step["id"] == snapshot.get("held_id")
                                        for step in steps):
                return
            waiting = finished and FINISH_KEY not in self.handles and FINISH_KEY not in self.state["acknowledged"]
            immediate, scheduled, timed = _checkpoints(snapshot, self._recipe_plan() if waiting else None)
            relevant = {item[0] for item in immediate} | timed
            for key in list(self.handles):
                if key not in relevant:
                    self._retire(key)
            for reminder in immediate:
                self._show(reminder)
            for deadline, step_id, end, reminder in scheduled:
                if reminder[0] not in self.state["acknowledged"]:
                    self.waits.append(asyncio.create_task(
                        self._wait(deadline, step_id, end, reminder, self.state["scope"])))
            if self.error == SOURCE_ERROR:
                self.error = None
                logger.info("Native BrewScribe lifecycle interpretation recovered")
        except (OSError, ValueError, TypeError, KeyError):
            logger.exception("Could not interpret a native brewing lifecycle checkpoint")
            for key in list(self.handles):
                self._retire(key)
            self._failure(SOURCE_ERROR)

    async def stop(self):
        if self.started:
            self.cbpi.step.remove_listener(self.on_event)
        self.started = False
        tasks = self.waits
        self._cancel_waits()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        for key in list(self.handles):
            self._retire(key)
        if self.writer is not None:
            await self.writer
