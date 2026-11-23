"""Readings Brew Day saves in BrewScribe from its reminder pop-ups, and what BrewScribe's page would save them as.

Brew Day's prompt for a reminder that asks for a reading can save that reading here, so the brewer needn't switch to
BrewScribe's tab. The entry must be the one BrewScribe's page saves after RECORD on the same reminder, so the functions
below follow the page's own rules (web/recipe.js, web/vessels.js and web/app.js) with what the server can see:
CraftBeerPi's recipe and kettles, and the brew log. What each browser keeps for itself (its equipment roles, a vessel
or stage the brewer chose there, a paused recipe, unsaved fields) never reaches the server, so these are the rules of a
page that follows the recipe, as the page does until the brewer says otherwise there.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from .recipe_reference import mash_ph_target
from .recipes import recipe_definition, step_phase
from .store import _same_json, superseded_entries

# The reminders Brew Day may save a reading for, by the title CraftBeerPi shows: the stage BrewScribe saves it in, the
# readings it takes, in the order Brew Day asks for them, and whether its words ask for the sample's temperature
# ("asked") or not ("optional"). Either way BrewScribe takes a temperature and never needs one; Brew Day shows a box
# for it only where asked. The same titles and stages as REMINDER_TARGETS in web/alarms.js, where RECORD on
# BrewScribe's page puts the cursor in the same reading.
READING_REMINDERS = {
    # CraftBeerPi's own early-mash reminder (StepController), which BrewScribe turns on at startup.
    "Check mash pH": {"stage": "mash_start", "readings": ("ph",), "sample_temperature": "optional"},
    # BrewScribe's own reminder (native_reminders.py), which says to record the cooled sample's temperature.
    "BrewScribe: Check mash pH before mash-out": {"stage": "mash_end", "readings": ("ph",), "sample_temperature": "asked"},
}
# The stages' names as BrewScribe's page shows them (manualCheckpoints in web/app.js).
STAGE_NAMES = {"mash_start": "Early mash", "mash_end": "End of mash"}
# Each kind of reading: its label, the values BrewScribe accepts, and the fewest decimals it's written with, here and on
# BrewScribe's page (PH_DECIMALS in web/math.js): 5.40, as Brew Day's pH box shows it.
READINGS = {"ph": {"label": "pH", "min": 0, "max": 14, "decimals": 2}}
# The cooled-sample temperatures BrewScribe's page takes without asking the brewer to check them, by temperature unit,
# bounds included: sampleTemperatureWarning in web/math.js warns below 10 °C and above 35 °C.
SAMPLE_USUAL = {"c": {"min": 10, "max": 35}, "f": {"min": 50, "max": 95}}
# The stages where BrewScribe's page shows the recipe's mash pH target beside its pH box (updateStageNavigation).
MASH_STAGES = ("mash", "mash_start", "mash_end")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def current_recipe_context(recipe: dict, prompts: list) -> Optional[dict]:
    """CraftBeerPi's current step, the stage BrewScribe's page follows it to, and the step's recipe reminder (recipe.js
    currentRecipeContext). None when the page can't tell the step: no steps, or more than one running."""
    steps = recipe["steps"]
    active = [step for step in steps if step["status"] == "A"]
    if not steps or len(active) > 1:
        return None
    if all(step["status"] == "D" for step in steps):
        return {"step": None, "stage": "transfer", "prompt": None, "planned": False}
    completed = [step for step in steps if step["status"] == "D"]
    if active:
        step = active[0]
    elif completed:
        step = completed[-1]
    else:
        step = next((item for item in steps if item["status"] == "I"), steps[0])
    planned = not active and not completed
    index = steps.index(step)
    after_boil = any(item["type"] == "BoilStep" and item["status"] == "D" for item in steps[:index])
    phase = None if after_boil else step_phase(step)
    kind, done = step["type"], step["status"] == "D"
    stage = None
    if phase == "sparge":
        stage = "last_runnings" if done else "first_runnings"
    elif phase == "mash_out":
        stage = "mash_end"
    elif kind == "HeatStep":
        if any(item["type"] == "MashStep" for item in steps[index + 1:]):
            stage = "strike_water"
    elif kind == "MashInStep" and planned:
        stage = "strike_water"
    elif kind == "MashStep":
        stage = "mash_end" if done else "mash_start"
    elif kind == "BoilStep":
        stage = "post_boil" if done else "pre_boil" if planned else "boil"
    elif after_boil:
        stage = "post_boil"
    matching = [prompt for prompt in prompts if prompt["kind"] == "step" and prompt.get("step_id") == step["id"]
                and prompt.get("recipe_name") == recipe["name"] and not prompt.get("superseded_by")]
    prompt = next((item for item in reversed(matching) if item.get("phase") == step["status"]),
                  matching[-1] if matching else None)
    return {"step": step, "stage": stage, "prompt": prompt, "planned": planned}


def stage_recipe_prompt(recipe: dict, prompts: list, stage: str) -> Optional[dict]:
    """The latest recipe reminder of the current recipe for a stage (recipe.js stageRecipePrompt)."""
    ids = {step["id"] for step in recipe["steps"]}
    matches = [prompt for prompt in prompts if prompt["kind"] == "step" and prompt.get("step_id") in ids
               and prompt.get("recipe_name") == recipe["name"] and not prompt.get("superseded_by")
               and (prompt.get("measurement_stage") == stage or stage in (prompt.get("followup_stages") or ()))]
    return matches[-1] if matches else None


def _kettle(step):
    return (step.get("props") or {}).get("Kettle")


def _configured(vessels, vessel_id):
    return next((vessel for vessel in vessels if vessel["id"] == vessel_id), None)


def _recipe_vessel(vessels, recipe, prompt, step_id):
    """The vessel the recipe gives a mash stage (vessels.js recipeVessel): (vessel, None), (None, why it can't tell),
    or None when the recipe doesn't say."""
    steps = recipe["steps"]
    context_step_id = (prompt or {}).get("step_id") or step_id
    linked = next((step for step in steps if step["id"] == context_step_id), None) if context_step_id else None
    if context_step_id and (
            linked is None or (prompt or {}).get("recipe_name") and prompt["recipe_name"] != recipe["name"]):
        return None, ("The linked reminder is not an available step of the current recipe. Choose the actual vessel; "
                      "the reminder link has not been changed.")
    if linked is not None and linked["type"] != "MashStep" and step_phase(linked) == "mash_out":
        applicable = [step for step in steps[:steps.index(linked)]
                      if step["type"] == "MashStep" and step_phase(step) != "sparge"]
        description = "mash steps before mash-out (sample vessel, not the heating vessel)"
    else:
        applicable = [step for step in steps
                      if step["type"] == "MashStep" and (linked is None or step["id"] == linked["id"])]
        description = "actual mash step"
    if not applicable:
        return ((None, "The linked recipe step does not identify this stage's vessel. Choose the actual vessel.")
                if linked is not None else None)
    kettles = {_kettle(step) for step in applicable}
    if not any(kettles):
        return None
    if len(kettles) != 1:
        return None, f"The recipe has ambiguous {description} vessels. Choose the actual vessel."
    vessel = _configured(vessels, kettles.pop())
    return ((vessel, None) if vessel is not None
            else (None, f"The recipe's {description} vessel is no longer configured. Choose the actual vessel."))


def suggested_vessel(vessels: list, recipe: dict, stage: str, prompt: Optional[dict] = None,
                     follow_step: Optional[dict] = None) -> tuple:
    """The vessel BrewScribe's page suggests for a reading in a mash stage (app.js resolveVessel, with vessels.js
    defaultVessel and recipeVessel): (vessel, None), or (None, why it can't tell, in the page's words). The page also
    keeps equipment roles, and vessels a brewer chose, in each browser; the server can't see those, so only the recipe
    and the kettles' names count here, as on a browser with none saved."""
    mash_out_heater = (stage == "mash_end" and follow_step is not None and follow_step["type"] != "MashStep"
                       and step_phase(follow_step) == "mash_out")
    if follow_step is not None and prompt is None and not mash_out_heater:
        step = next((item for item in recipe["steps"] if item["id"] == follow_step["id"]), None)
        kettle = _kettle(step) if step is not None else None
        if kettle:
            vessel = _configured(vessels, kettle)
            return ((vessel, None) if vessel is not None
                    else (None, "The confirmed recipe step's vessel is no longer configured. Choose the actual vessel."))
    from_recipe = _recipe_vessel(vessels, recipe, prompt, follow_step["id"] if follow_step is not None else None)
    if from_recipe is not None:
        return from_recipe
    named = [vessel for vessel in vessels if re.sub(r"\s+", " ", vessel["name"].strip()).lower() == "mash tun"]
    if len(named) == 1:
        return named[0], None
    # The page's words without its advice to save an Equipment role: a role stays in the browser it's saved in, so it
    # never decides the vessel of a reading from Brew Day.
    return None, ("More than one configured vessel matches Mash Tun. Choose the actual vessel." if named
                  else "No unique Mash Tun is identified. Choose the actual vessel.")


def log_recipe(link: Optional[dict], current: Optional[dict]) -> Optional[dict]:
    """The recipe BrewScribe's page reads a log's vessels and targets from (recipeForLog in app.js): the one the log
    confirmed, while it has one, even when CraftBeerPi has since loaded another; else CraftBeerPi's current recipe."""
    return link["recipe"] if link and link["recipe"] is not None else current


def recipe_target(kind: str, stage: str, recipe: Optional[dict], plan: Optional[dict] = None):
    """The target BrewScribe's page shows beside a reading's box: in a mash stage, the brew's mash pH target, as
    "recipe target 5.2" (updateStageNavigation in app.js). That's the recipe file's mash pH, from the open brew's plan,
    else the log's recipe's mash_ph_target (mash_ph_target in recipe_reference.py); None when neither gives one."""
    if kind != "ph" or stage not in MASH_STAGES:
        return None
    return mash_ph_target(plan.get("mash_ph") if isinstance(plan, dict) else None, recipe)


def reading_context(stage: str, vessels: list, current: dict, link: Optional[dict], prompts: list) -> dict:
    """What BrewScribe's page saves a reading in `stage` with, after RECORD on its reminder: the recipe link, the recipe
    reminder and the vessel, or why it can't tell the vessel; and the log's recipe, which the vessel comes from.

    The page links a reading to the recipe the log follows while CraftBeerPi still has that recipe (restoreDraft and
    followConfirmedRecipe in app.js). RECORD on the stage the recipe is at keeps the recipe's current step and that
    step's reminder (openStage, followConfirmedRecipe). On another stage it keeps the current step's reminder when that
    reminder names the stage, and otherwise takes the recipe's latest reminder for the stage (goToStage, chooseContext).
    With no recipe to follow, a reading has no recipe reminder.
    """
    linked_recipe = link["recipe"] if link else None
    following = linked_recipe is not None and _same_json(recipe_definition(linked_recipe), recipe_definition(current))
    prompt = follow_step = None
    if following:
        live = current_recipe_context(current, prompts)
        if live is not None and live["stage"] == stage:
            prompt = live["prompt"]
            follow_step = None if live["planned"] else live["step"]
        else:
            shown = live["prompt"] if live is not None else None
            if shown and (shown.get("measurement_stage") == stage or stage in (shown.get("followup_stages") or ())):
                prompt = shown
            else:
                prompt = stage_recipe_prompt(current, prompts, stage)
    recipe = log_recipe(link, current)
    vessel, problem = suggested_vessel(vessels, recipe, stage, prompt, follow_step)
    return {
        "recipe_link_id": link["entry_id"] if following else None,
        "recipe_prompt_id": prompt["prompt_id"] if prompt else None,
        "vessel": vessel, "vessel_problem": problem, "recipe": recipe,
    }


def reading_data(stage: str, reading: dict, context: dict) -> dict:
    """The entry's data, as saveEntries in app.js builds it: entryData's fields, then the recipe link, the recipe
    reminder and the stage."""
    data = {"vessel": context["vessel"]["name"], "vessel_id": context["vessel"]["id"], "value": reading["value"]}
    if "temperature" in reading:
        data["temperature"] = reading["temperature"]
        data["temperature_unit"] = reading["temperature_unit"]
    if context["recipe_link_id"]:
        data["recipe_link_id"] = context["recipe_link_id"]
    if context["recipe_prompt_id"]:
        data["recipe_prompt_id"] = context["recipe_prompt_id"]
    data["measurement_stage"] = stage
    return data


def number_text(value) -> str:
    """A number as BrewScribe's page writes it, which is JavaScript's String(number): 5.42, and 5 rather than 5.0."""
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    text = repr(value)
    if "e" not in text:
        return text
    mantissa, power = text.split("e")
    if -7 < int(power) < 21:
        return format(Decimal(text), "f")
    return f"{mantissa}e{'+' if int(power) > 0 else '-'}{abs(int(power))}"


def reading_number(value, decimals: int) -> str:
    """A reading's number for the brewer to read, as BrewScribe's page writes it (readingNumber in web/math.js): as
    saved, with zeros added up to `decimals` places but never rounded, so 5.4 is "5.40" and 5.425 stays "5.425". A
    number written with an exponent, such as 1e-7, stays as it is."""
    text = number_text(value)
    whole, _, fraction = text.partition(".")
    return text if "e" in text or len(fraction) >= decimals else f"{whole}.{fraction.ljust(decimals, '0')}"


def reading_text(kind: str, value) -> str:
    """A reading's value as the page shows it in its stage and in "✓ pH 5.40 recorded" (entryValue in app.js)."""
    return f"{READINGS[kind]['label']} {reading_number(value, READINGS[kind]['decimals'])}"


def standing_reading(entries, stage: str, kind: str):
    """The reading BrewScribe's page shows for a reminder as "✓ pH 5.42 recorded" (alarms.js reminderRecorded): the
    newest of that kind in the stage, leaving out those corrected or withdrawn. The page reads times to the millisecond
    and keeps entries in entry ID order, so a tie goes to the lowest ID."""
    gone = superseded_entries(entries)
    readings = sorted((entry for entry in entries if entry.kind == kind and entry.entry_id not in gone
                       and entry.data.get("measurement_stage") == stage), key=lambda entry: entry.entry_id)
    return max(readings, key=_milliseconds, default=None)


def _milliseconds(entry):
    return (datetime.fromisoformat(entry.occurred_at.replace("Z", "+00:00")) - _EPOCH) // timedelta(milliseconds=1)


def reminder_answer(title: str, temperature_unit: Optional[str], context: Optional[dict] = None, entries=(),
                    plan: Optional[dict] = None) -> dict:
    """One reminder in the answer to GET /api/brew-day/readings, its sample temperatures in temperature_unit. Without
    a context there's no open log to save in. plan is the open brew's plan from its recipe file (recipe_plan in
    summary.py), or None."""
    reminder = READING_REMINDERS[title]
    stage = reminder["stage"]
    usual = SAMPLE_USUAL.get(temperature_unit)
    readings = []
    for kind in reminder["readings"]:
        saved = standing_reading(entries, stage, kind)
        readings.append({
            "kind": kind, **READINGS[kind], "sample_temperature": reminder["sample_temperature"],
            "sample_usual": dict(usual) if usual else None,
            "target": recipe_target(kind, stage, context["recipe"], plan) if context else None,
            "saved": None if saved is None else {
                "entry_id": saved.entry_id, "value": saved.data["value"],
                "text": reading_text(kind, saved.data["value"]), "occurred_at": saved.occurred_at,
            },
        })
    return {
        "title": title, "stage": stage, "stage_name": STAGE_NAMES[stage],
        "vessel": context["vessel"]["name"] if context and context["vessel"] else None,
        "vessel_problem": context["vessel_problem"] if context else None,
        "page": f"/#stage={stage}&focus={reminder['readings'][0]}",
        "readings": readings,
    }


def reading_receipt(entry) -> dict:
    """The answer to a saved reading, from the entry as BrewScribe saved it, so sending it again gets the same one."""
    stage, vessel = entry.data["measurement_stage"], entry.data["vessel"]
    return {
        "entry_id": entry.entry_id, "day_id": entry.day_id, "stage": stage, "vessel": vessel,
        "text": f"{reading_text(entry.kind, entry.data['value'])} saved in BrewScribe ({STAGE_NAMES[stage]}, {vessel})",
    }
