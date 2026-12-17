"""Readings Brew Day saves in BrewScribe from its reminder pop-ups, and what BrewScribe's page would save them as.

Brew Day's prompt for a reminder that asks for a reading can save it here, so the brewer needn't switch to BrewScribe's
tab. Each entry must be the one BrewScribe's page saves at the same stage, so the functions below follow the page's own
rules (web/recipe.js, web/vessels.js and web/app.js) with what the server can see: CraftBeerPi's recipe and kettles,
and the brew log. What each browser keeps for itself (its equipment roles, a vessel or stage the brewer chose there, a
paused recipe, unsaved fields) never reaches the server, so these are the rules of a page that follows the recipe, as
the page does until the brewer says otherwise there.

Brew Day also shows the newest volume read in each vessel, in place of CraftBeerPi's worked-out level (vessel_volumes).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from .calculations import (
    boil_off_required, dilution_water, dry_extract_pounds, gravity_points, refractometer_from_entry,
)
from .recipe_reference import mash_ph_target
from .recipes import recipe_identity, step_phase
from .report_data import logged_recipe, sparge_levels
from .store import SPARGE_WATER, superseded_entries

# The sparge water's two reminders (native_reminders.py): the HLT's level as the sparge starts, kept until the level
# after it, which saves the sparge water.
LEVEL_BEFORE = "BrewScribe: HLT level before the sparge"
LEVEL_AFTER = "BrewScribe: HLT level after the sparge"
# The source of a reading saved from Brew Day's reminder pop-up. It shows where every entry's source does: the
# download's events.csv and summary.json, and the raw Record details under an entry on BrewScribe's page. It also tells
# Brew Day which of the volumes in vessel_volumes came from its own box.
BREW_DAY_SOURCE = "brew-day"


def _asked(kind):
    return {"kind": kind, "asked": True}


def _offered(kind):
    return {"kind": kind, "asked": False}


# The reminders Brew Day may save readings for, by the title CraftBeerPi shows: the stage BrewScribe saves them in, and
# the readings each takes, in the order Brew Day asks for them. A reading the reminder's own words ask for is asked; an
# offered one is one the brewer often takes then. BrewScribe never needs any of them. The same titles and stages as
# REMINDER_TARGETS in web/alarms.js, where RECORD on BrewScribe's page opens the same stage.
READING_REMINDERS = {
    # CraftBeerPi's own early-mash reminder (StepController), which BrewScribe turns on at startup.
    "Check mash pH": {"stage": "mash_start", "readings": (_asked("ph"),)},
    # The rest are BrewScribe's own reminders (native_reminders.py).
    "BrewScribe: Check mash pH before mash-out": {"stage": "mash_end", "readings": (_asked("ph"),)},
    # The HLT's fill. Its treatments stay on BrewScribe's page.
    "BrewScribe: Record strike water": {"stage": "strike_water", "readings": (_asked("volume"),)},
    LEVEL_BEFORE: {"stage": "sparge_water", "readings": (_asked("level"),)},
    "BrewScribe: Check first runnings": {"stage": "first_runnings", "readings": (_asked("gravity"), _offered("ph"))},
    "BrewScribe: Check last runnings": {
        "stage": "last_runnings", "readings": (_asked("gravity"), _offered("ph"), _offered("volume"))},
    LEVEL_AFTER: {"stage": "sparge_water", "readings": (_asked("sparge_water"),)},
    "BrewScribe: Record before-boil readings": {"stage": "pre_boil", "readings": (_asked("volume"), _asked("gravity"))},
    "BrewScribe: Record after-boil readings": {
        "stage": "post_boil", "readings": (_asked("volume"), _asked("gravity"), _offered("ph"))},
    "BrewScribe: Record final volume and OG": {"stage": "transfer", "readings": (_asked("volume"), _asked("gravity"))},
    # The same reminder as an older BrewScribe titles it: CraftBeerPi keeps a reminder up across an update.
    "BrewScribe: Review the finished brew": {"stage": "transfer", "readings": (_asked("volume"), _asked("gravity"))},
}
# The stages' names as BrewScribe's page shows them (manualCheckpoints in web/app.js).
STAGE_NAMES = {
    "strike_water": "HLT water prep", "mash_start": "Early mash", "mash_end": "End of mash",
    "sparge_water": "Sparge water", "first_runnings": "First runnings", "last_runnings": "Last runnings",
    "pre_boil": "Before boil", "boil": "Boil", "post_boil": "After boil", "transfer": "Final volume / transfer",
}
# The stage only older brews could save mash readings in, as BrewScribe's page names it (stageName in web/app.js).
EARLIER_STAGE_NAMES = {"mash": "During mash (earlier entry)"}
# Each kind of reading Brew Day may send: its label, what the brewer's sentences call it, and the box a link to
# BrewScribe's page puts the cursor in.
LABELS = {"ph": "pH", "gravity": "Gravity", "volume": "Volume", "level": "HLT level before the sparge",
          "sparge_water": "Sparge water"}
NAMES = {"ph": "pH", "gravity": "gravity", "volume": "volume", "level": "the HLT's level before the sparge",
         "sparge_water": "sparge water"}
LINK_FOCUS = {"ph": "ph", "gravity": "gravity", "volume": "volume", "level": "level-before",
              "sparge_water": "level-after"}
# A pH: what BrewScribe accepts, the fewest decimals it's written with here and on BrewScribe's page (PH_DECIMALS in
# web/math.js), 5.40 as Brew Day's pH box shows it, and usual, the range the page's slider covers and where it starts
# (readingRange in web/app.js), for Brew Day's keys.
READINGS = {"ph": {"label": "pH", "min": 0, "max": 14, "decimals": 2, "usual": {"min": 4, "max": 7, "start": 5.4}}}
# The stages whose reminders' words ask for the pH sample's temperature: End of mash ("record its actual temperature")
# and After boil ("Keep each sample's own temperature").
PH_SAMPLE_ASKED = ("mash_end", "post_boil")
# Gravity as Brew Day offers it, in this order, each with what BrewScribe accepts, its fewest decimals and the page's
# slider range. A hydrometer's reading depends on the sample's temperature, so it's asked for. A refractometer's
# temperature compensation (ATC) usually covers it, so it's offered, unless the brewer's setup says there's none.
GRAVITY_CHOICES = (
    {"instrument": "hydrometer", "scale": "sg", "label": "SG", "min": 0.9, "max": 1.5, "decimals": 3,
     "usual": {"min": 1.0, "max": 1.12, "start": 1.05}},
    {"instrument": "refractometer", "scale": "brix", "label": "°Bx", "min": 0, "max": 100, "decimals": 1,
     "usual": {"min": 0, "max": 25, "start": 12}},
    {"instrument": "hydrometer", "scale": "plato", "label": "°P", "min": 0, "max": 100, "decimals": 1,
     "usual": {"min": 0, "max": 25, "start": 12}},
)
SCALES = {choice["scale"]: choice for choice in GRAVITY_CHOICES}
# The choice to start in when no gravity has been saved: the hydrometer in SG.
FIRST_CHOICE = {"instrument": "hydrometer", "scale": "sg"}
# Volumes, levels and the sparge water by unit: the word Brew Day shows, the fewest decimals, and the page's slider
# range.
VOLUME_UNITS = {
    "us_gal": {"label": "gal", "decimals": 2, "usual": {"min": 0, "max": 20, "start": 5}},
    "l": {"label": "L", "decimals": 1, "usual": {"min": 0, "max": 80, "start": 20}},
}
LITRES_PER_US_GALLON = 3.785411784
# The cooled-sample temperatures BrewScribe's page takes without asking the brewer to check them, by temperature unit,
# bounds included: sampleTemperatureWarning in web/math.js warns below 10 °C and above 35 °C.
SAMPLE_USUAL = {"c": {"min": 10, "max": 35}, "f": {"min": 50, "max": 95}}
# The stages where BrewScribe's page shows the recipe's mash pH target beside its pH box (updateStageNavigation).
MASH_STAGES = ("mash", "mash_start", "mash_end")
# Each stage's equipment role and the kettle names it goes by (equipmentRoles and stageRole in web/vessels.js).
ROLES = {
    "hlt": {"name": "HLT / Hot Liquor Tank", "aliases": ("hlt", "hot liquor tank"),
            "stages": ("strike_water", "sparge_water")},
    "mash": {"name": "Mash Tun", "aliases": ("mash tun",), "stages": ("mash", "mash_start", "mash_end")},
    "boil": {"name": "Boil Kettle", "aliases": ("boil kettle",),
             "stages": ("first_runnings", "last_runnings", "pre_boil", "boil", "post_boil", "transfer")},
}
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
        stage = "last_runnings" if done else "sparge_water"
    elif phase == "mash_out":
        stage = "mash_end"
    elif kind in ("HeatStep", "BrewStart"):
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


def which_kettle(reason):
    """Why BrewScribe can't tell a reading's kettle, in words Brew Day shows as they are. Brew Day adds its own advice
    to record the reading on BrewScribe's page, which has its own words for the same problems (web/vessels.js)."""
    return f"BrewScribe can't tell which kettle: {reason}."


def _recipe_vessel(vessels, recipe, stage, prompt, step_id):
    """The vessel the recipe gives a stage in the mash or the boil kettle (vessels.js recipeVessel): (vessel, None),
    (None, why it can't tell), or None when the recipe doesn't say. HLT water prep and Sparge water never ask it."""
    steps = recipe["steps"]
    context_step_id = (prompt or {}).get("step_id") or step_id
    linked = next((step for step in steps if step["id"] == context_step_id), None) if context_step_id else None
    if context_step_id and (
            linked is None or (prompt or {}).get("recipe_name") and prompt["recipe_name"] != recipe["name"]):
        return None, which_kettle("this reminder's step isn't in the loaded recipe")
    role = stage_role(stage)
    # The steps whose kettle counts, and what to call one of them and several.
    if role == "mash" and linked is not None and linked["type"] != "MashStep" and step_phase(linked) == "mash_out":
        # The sample comes from the mash, not from the kettle heating the mash-out.
        applicable = [step for step in steps[:steps.index(linked)]
                      if step["type"] == "MashStep" and step_phase(step) != "sparge"]
        named = ("mash step before mash-out", "mash steps before mash-out")
    elif stage == "post_boil" and linked is not None and _kettle(linked):
        applicable, named = [linked], ("after-boil step", "after-boil steps")
    else:
        kind = {"mash": "MashStep", "boil": "BoilStep"}.get(role)
        applicable = ([step for step in steps if step["type"] == kind] if kind
                      else [linked] if linked is not None else [])
        # The runnings, after the boil and the transfer take any boil step's kettle; the others the linked step's.
        if linked is not None and stage not in ("first_runnings", "last_runnings", "post_boil", "transfer"):
            applicable = [step for step in applicable if step["id"] == linked["id"]]
        named = (("mash step", "mash steps") if kind == "MashStep"
                 else ("boil step", "boil steps") if kind == "BoilStep"
                 else ("step for this reminder", "steps for this reminder"))
    if not applicable:
        return ((None, which_kettle("the recipe's step for this reminder doesn't name one"))
                if linked is not None and stage not in ("first_runnings", "last_runnings", "transfer") else None)
    kettles = {_kettle(step) for step in applicable}
    if not any(kettles):
        return None
    if len(kettles) != 1:
        return None, which_kettle(f"the recipe's {named[1]} don't all name the same one")
    vessel = _configured(vessels, kettles.pop())
    several = len(applicable) > 1
    return ((vessel, None) if vessel is not None
            else (None, which_kettle(f"the recipe's {named[several]} {'name' if several else 'names'} one "
                                     "CraftBeerPi no longer has")))


def stage_role(stage: str) -> Optional[str]:
    """The equipment role a stage's readings go in: hlt, mash or boil (stageRole in web/vessels.js)."""
    return next((role for role, item in ROLES.items() if stage in item["stages"]), None)


def _named_vessel(vessels, stage):
    """The only kettle named as the stage's role usually is (vessels.js defaultVessel, without equipment roles):
    (vessel, None), or (None, why not), in Brew Day's words. An equipment role saved on BrewScribe's page stays in the
    browser it's saved in, so it never decides the vessel of a reading from Brew Day."""
    role = ROLES[stage_role(stage)]
    named = [vessel for vessel in vessels if re.sub(r"\s+", " ", vessel["name"].strip()).lower() in role["aliases"]]
    if len(named) == 1:
        return named[0], None
    called = role["name"].replace(" / ", " or ")
    return None, which_kettle(f"more than one is called {called}" if named else f"none is called {called}")


def suggested_vessel(vessels: list, recipe: dict, stage: str, prompt: Optional[dict] = None,
                     follow_step: Optional[dict] = None) -> tuple:
    """The vessel BrewScribe's page suggests for a reading in a stage (app.js resolveVessel, with vessels.js
    defaultVessel and recipeVessel): (vessel, None), or (None, why it can't tell, for Brew Day to show). The page also
    keeps equipment roles, and vessels a brewer chose, in each browser; the server can't see those, so only the recipe
    and the kettles' names count here, as on a browser with none saved."""
    if stage in ROLES["hlt"]["stages"]:
        # Water preparation and the sparge water come from the HLT, whichever kettle the recipe heats.
        return _named_vessel(vessels, stage)
    mash_out_heater = (stage == "mash_end" and follow_step is not None and follow_step["type"] != "MashStep"
                       and step_phase(follow_step) == "mash_out")
    if (follow_step is not None and prompt is None and not mash_out_heater
            and stage not in ("first_runnings", "last_runnings", "transfer")):
        step = next((item for item in recipe["steps"] if item["id"] == follow_step["id"]), None)
        kettle = _kettle(step) if step is not None else None
        if kettle:
            vessel = _configured(vessels, kettle)
            return ((vessel, None) if vessel is not None
                    else (None, which_kettle("the recipe step BrewScribe is following names one CraftBeerPi no longer "
                                             "has")))
    from_recipe = _recipe_vessel(vessels, recipe, stage, prompt, follow_step["id"] if follow_step is not None else None)
    if from_recipe is not None:
        return from_recipe
    return _named_vessel(vessels, stage)


def log_recipe(link: Optional[dict], current: Optional[dict], entries=()) -> Optional[dict]:
    """The recipe BrewScribe's page reads a log's vessels and targets from (recipeForLog in app.js): CraftBeerPi's
    current recipe while it's the one the log follows, with the settings it has now; when CraftBeerPi has since loaded
    another, the one the log follows as CraftBeerPi last showed it in the log's entries (logged_recipe); and
    CraftBeerPi's current recipe when the log follows none."""
    linked = link["recipe"] if link else None
    if linked is None or current is not None and recipe_identity(current) == recipe_identity(linked):
        return current
    return logged_recipe(entries) or linked


def recipe_target(kind: str, stage: str, recipe: Optional[dict]):
    """The target BrewScribe's page shows beside a reading's box: in a mash stage, the brew's mash pH target, as
    "recipe target 5.2" (updateStageNavigation in app.js). That's the log's recipe's mash_ph_target (mash_ph_target in
    recipe_reference.py), never the recipe file's mash pH; None when the recipe has none."""
    if kind != "ph" or stage not in MASH_STAGES:
        return None
    return mash_ph_target(recipe)


def reading_context(stage: str, vessels: list, current: dict, link: Optional[dict], prompts: list,
                    entries=()) -> dict:
    """What BrewScribe's page saves a reading in `stage` with, after RECORD on its reminder: the recipe link, the recipe
    reminder and the vessel, or why it can't tell the vessel; and the log's recipe, which the vessel comes from
    (log_recipe, from the log's entries).

    The page links a reading to the recipe the log follows while CraftBeerPi still has that recipe, whatever settings
    it has now (recipe_identity; restoreDraft and followConfirmedRecipe in app.js). RECORD on the stage the recipe is at
    keeps the recipe's current step and that step's reminder (openStage, followConfirmedRecipe). On another stage it
    keeps the current step's reminder when that reminder names the stage, and otherwise takes the recipe's latest
    reminder for the stage (goToStage, chooseContext). With no recipe to follow, a reading has no recipe reminder.
    """
    linked_recipe = link["recipe"] if link else None
    following = linked_recipe is not None and recipe_identity(linked_recipe) == recipe_identity(current)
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
    recipe = log_recipe(link, current, entries)
    vessel, problem = suggested_vessel(vessels, recipe, stage, prompt, follow_step)
    return {
        "recipe_link_id": link["entry_id"] if following else None,
        "recipe_prompt_id": prompt["prompt_id"] if prompt else None,
        "vessel": vessel, "vessel_problem": problem, "recipe": recipe,
    }


def entry_fields(reading: dict, refractometer: Optional[dict] = None, temperature_unit: Optional[str] = None,
                 kept: Optional[dict] = None) -> dict:
    """A reading's own fields in its entry, as entryData in web/app.js writes them for that kind. A °Bx reading carries
    the brewer's refractometer setup, as refractometerData does, with its calibration temperature in the reading's
    temperature unit, else temperature_unit. A sparge water worked out from the HLT's levels uses the level kept before
    the sparge, and the time it was given, unless the level before is sent too."""
    kind = reading["kind"]
    if kind in ("ph", "gravity"):
        fields = ({"instrument": reading["instrument"], "scale": reading["scale"]} if kind == "gravity" else {})
        fields["value"] = reading["value"]
        if (reading.get("instrument"), reading.get("scale")) == ("refractometer", "brix"):
            fields.update(refractometer_fields(reading, refractometer, temperature_unit))
        elif "temperature" in reading:
            fields.update(temperature=reading["temperature"], temperature_unit=reading["temperature_unit"])
        return fields
    if kind == "sparge_water" and "value" not in reading:
        before = reading["level_before"] if "level_before" in reading else kept["value"]
        fields = {"value": sparge_water(before, reading["level_after"]), "level_before": before,
                  "level_after": reading["level_after"]}
        if "level_before" not in reading:
            fields["level_before_at"] = kept["given_at"]
    else:
        fields = {"value": reading["value"]}
    return {**fields, "unit": reading["unit"], "basis": "observed"}


def refractometer_fields(reading: dict, refractometer: Optional[dict], temperature_unit: Optional[str]) -> dict:
    """A °Bx reading's refractometer fields (refractometerData in web/app.js): the setup's temperature compensation and
    wort correction factor, never a guessed one, and its calibration temperature, in the sample's temperature unit when
    there is one. The ATC range is the brewer's check on one sample, so a reading from Brew Day hasn't confirmed it."""
    setup = refractometer or {}
    fields = {"temperature_compensation": setup.get("temperature_compensation", "unknown"), "atc_range_confirmed": False}
    if "wort_correction_factor" in setup:
        fields["wort_correction_factor"] = setup["wort_correction_factor"]
    if "temperature" in reading:
        fields.update(temperature=reading["temperature"], temperature_unit=reading["temperature_unit"])
    if "calibration_temperature" in setup:
        unit = reading.get("temperature_unit") or temperature_unit or setup["calibration_temperature_unit"]
        calibration = setup["calibration_temperature"]
        if setup["calibration_temperature_unit"] != unit:
            calibration = calibration * 9 / 5 + 32 if unit == "f" else (calibration - 32) * 5 / 9
        fields.update(calibration_temperature=calibration, temperature_unit=unit)
    return fields


def sparge_water(before, after) -> float:
    """The HLT's level before the sparge less its level after, worked out in exact decimals: 10.0 and 4.6 give 5.4."""
    return float(Decimal(repr(before)) - Decimal(repr(after)))


def reading_data(stage: str, fields: dict, context: dict) -> dict:
    """The entry's data, as saveEntries in app.js builds it: the vessel and entryData's fields, then the recipe link,
    the recipe reminder and the stage."""
    data = {"vessel": context["vessel"]["name"], "vessel_id": context["vessel"]["id"], **fields}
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


def _places(values, decimals: int) -> int:
    """How many decimals numbers written together get: at least decimals, and as many as the longest has, so they're
    never rounded and line up."""
    written = [number_text(value) for value in values]
    return max([decimals] + [len(text.partition(".")[2]) for text in written if "e" not in text])


def gravity_text(value, scale: str) -> str:
    """A gravity as Brew Day shows it, with at least its scale's decimals: "1.048 SG", "12.5 °Bx", "12.0 °P"."""
    choice = SCALES[scale]
    return f"{reading_number(value, choice['decimals'])} {choice['label']}"


def volume_text(value, unit: str) -> str:
    """A volume as Brew Day shows it, with at least its unit's decimals: "6.40 gal", "24.2 L"."""
    spec = VOLUME_UNITS[unit]
    return f"{reading_number(value, spec['decimals'])} {spec['label']}"


def sparge_text(data: dict) -> str:
    """A sparge water as Brew Day shows it: "5.40 gal (HLT 10.00 → 4.60)" when it was worked out from the HLT's levels,
    the three numbers with the same decimals so they add up, else just the volume: "5.50 gal"."""
    levels = sparge_levels(data)
    if levels is None:
        return volume_text(data["value"], data["unit"])
    spec = VOLUME_UNITS[data["unit"]]
    places = _places((data["value"], *levels), spec["decimals"])
    value, before, after = (reading_number(number, places) for number in (data["value"], *levels))
    return f"{value} {spec['label']} ({data['vessel']} {before} → {after})"


def level_text(level: dict) -> str:
    """The HLT's level before the sparge as Brew Day shows it: "HLT 10.00 gal before the sparge"."""
    return f"{level['vessel']} {volume_text(level['value'], level['unit'])} before the sparge"


def standing_reading(entries, stage: str, kind: str):
    """The reading BrewScribe's page shows for a reminder as "✓ pH 5.42 recorded" (alarms.js reminderRecorded): the
    newest of that kind in the stage, leaving out those corrected or withdrawn. The page reads times to the millisecond
    and keeps entries in entry ID order, so a tie goes to the lowest ID."""
    return newest_reading(entries, kind, stage)


def newest_reading(entries, kind: str, stage: Optional[str] = None):
    """The newest reading of a kind standing in a brew log, in one stage or any, by the same rule as standing_reading."""
    gone = superseded_entries(entries)
    readings = sorted((entry for entry in entries if entry.kind == kind and entry.entry_id not in gone
                       and (stage is None or entry.data.get("measurement_stage") == stage)),
                      key=lambda entry: entry.entry_id)
    return max(readings, key=_milliseconds, default=None)


def _milliseconds(entry):
    return _instant_milliseconds(entry.occurred_at)


def _instant_milliseconds(instant: str) -> int:
    return (datetime.fromisoformat(instant.replace("Z", "+00:00")) - _EPOCH) // timedelta(milliseconds=1)


def most_used_volume_unit(entries) -> Optional[str]:
    """The unit most used by a brew log's volume readings, as its report takes it (Sheet.volume_unit in report_data.py):
    US gallons on a tie, and None with no volume readings."""
    gone = superseded_entries(entries)
    units = Counter(entry.data.get("unit") for entry in entries
                    if entry.kind == "volume" and entry.entry_id not in gone)
    counted = [unit for unit in VOLUME_UNITS if units[unit]]
    return max(counted, key=lambda unit: units[unit]) if counted else None


def gravity_choice(entry) -> dict:
    """The gravity choice Brew Day's box starts in: the instrument and scale of the brewer's newest gravity reading,
    when Brew Day offers that pair, else the hydrometer in SG."""
    pair = (entry.data.get("instrument"), entry.data.get("scale")) if entry is not None else None
    if any(pair == (choice["instrument"], choice["scale"]) for choice in GRAVITY_CHOICES):
        return {"instrument": pair[0], "scale": pair[1]}
    return dict(FIRST_CHOICE)


def refractometer_setup(entry) -> Optional[dict]:
    """The brewer's refractometer setup, from a °Bx reading saved with it (BrewDayStore.newest_refractometer_reading):
    its wort correction factor, temperature compensation, and calibration temperature with that temperature's unit,
    each only when the reading has it. The sample's own temperature and its ATC check aren't the setup, so they stay
    behind. None with no such reading."""
    if entry is None:
        return None
    data = entry.data
    setup = {"wort_correction_factor": data["wort_correction_factor"]}
    if "temperature_compensation" in data:
        setup["temperature_compensation"] = data["temperature_compensation"]
    if "calibration_temperature" in data and data.get("temperature_unit") in SAMPLE_USUAL:
        setup.update(calibration_temperature=data["calibration_temperature"],
                     calibration_temperature_unit=data["temperature_unit"])
    return setup


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _og_target(stage: str, plan: Optional[dict]) -> Optional[dict]:
    """The recipe's planned OG for Brew Day's gravity box: at Final volume / transfer, and at After boil when the recipe
    adds no top-up water, as the last reminder takes the OG (finish_message in native_reminders.py)."""
    og = plan.get("og") if isinstance(plan, dict) else None
    if not _number(og) or not (stage == "transfer" or stage == "post_boil" and plan.get("top_up") is not True):
        return None
    value = round(og, SCALES["sg"]["decimals"])
    return {"value": value, "scale": "sg", "text": f"recipe OG {value:.3f}"}


def _volume_target(kind: str, stage: str, plan: Optional[dict], unit: Optional[str]) -> Optional[dict]:
    """The recipe file's volume for Brew Day's box, in unit: its boil volume (the report's planned volume before the
    boil) at Before boil and Last runnings, where it says how much to collect, and its sparge volume (the report's
    planned sparge liquor) for the sparge water."""
    if unit not in VOLUME_UNITS or not isinstance(plan, dict):
        return None
    if kind == "volume" and stage in ("pre_boil", "last_runnings"):
        litres, words = plan.get("boil_litres"), "recipe boil volume"
    elif kind == "sparge_water":
        litres, words = plan.get("sparge_litres"), "recipe sparge"
    else:
        return None
    if not _number(litres) or litres <= 0:
        return None
    spec = VOLUME_UNITS[unit]
    value = round(litres / LITRES_PER_US_GALLON if unit == "us_gal" else litres, spec["decimals"])
    return {"value": value, "unit": unit, "text": f"{words} {value:.{spec['decimals']}f} {spec['label']}"}


def _saved_entry(kind: str, entry) -> dict:
    """A reading standing in a stage, for Brew Day: its ID, value and words, and what else its kind needs."""
    data = entry.data
    if kind == "ph":
        return {"entry_id": entry.entry_id, "value": data["value"], "text": reading_text("ph", data["value"]),
                "occurred_at": entry.occurred_at}
    if kind == "gravity":
        return {"entry_id": entry.entry_id, "value": data["value"], "instrument": data["instrument"],
                "scale": data["scale"], "text": gravity_text(data["value"], data["scale"]),
                "occurred_at": entry.occurred_at}
    saved = {"entry_id": entry.entry_id, "value": data["value"], "unit": data["unit"]}
    if kind == "sparge_water":
        saved.update(level_before=data.get("level_before"), level_after=data.get("level_after"),
                     text=sparge_text(data))
    else:
        saved["text"] = volume_text(data["value"], data["unit"])
    return {**saved, "occurred_at": entry.occurred_at}


def _level_saved(kept: Optional[dict], entries) -> Optional[dict]:
    """The level before the sparge for Brew Day's level box: the one BrewScribe is keeping, else the level before of
    the sparge water standing, else None."""
    if kept is None:
        water = standing_reading(entries, "sparge_water", "volume")
        levels = sparge_levels(water.data) if water is not None else None
        if levels is None:
            return None
        kept = {"value": levels[0], "unit": water.data["unit"], "vessel": water.data["vessel"]}
    return {"value": kept["value"], "unit": kept["unit"], "text": level_text(kept)}


def _reading(kind: str, asked: bool, stage: str, facts: dict, context: Optional[dict], entries) -> dict:
    """One reading of a reminder in the answer to GET /api/brew-day/readings."""
    plan = facts.get("plan") if context else None
    usual = SAMPLE_USUAL.get(facts.get("temperature_unit"))
    if kind == "ph":
        spec = READINGS["ph"]
        saved = standing_reading(entries, stage, "ph")
        return {"kind": "ph", **spec, "usual": dict(spec["usual"]), "asked": asked,
                "sample_temperature": "asked" if stage in PH_SAMPLE_ASKED else "optional",
                "sample_usual": dict(usual) if usual else None,
                "target": recipe_target("ph", stage, context["recipe"]) if context else None,
                "saved": None if saved is None else _saved_entry("ph", saved)}
    if kind == "gravity":
        setup = facts.get("refractometer")
        choices = [{**choice, "usual": dict(choice["usual"]), "sample_temperature": _gravity_sample(choice, setup)}
                   for choice in GRAVITY_CHOICES]
        chosen = facts.get("chosen") or dict(FIRST_CHOICE)
        start = next(choice for choice in choices if (choice["instrument"], choice["scale"]) ==
                     (chosen["instrument"], chosen["scale"]))
        saved = standing_reading(entries, stage, "gravity")
        return {"kind": "gravity", "label": LABELS["gravity"], "asked": asked, "usual": dict(start["usual"]),
                "sample_temperature": start["sample_temperature"], "sample_usual": dict(usual) if usual else None,
                "choices": choices, "chosen": dict(chosen), "refractometer": dict(setup) if setup else None,
                "target": _og_target(stage, plan), "saved": None if saved is None else _saved_entry("gravity", saved)}
    unit = facts.get("volume_unit")
    spec = VOLUME_UNITS.get(unit)
    reading = {"kind": kind, "label": LABELS[kind], "asked": asked, "unit": unit, "min": 0, "max": None,
               "decimals": spec["decimals"] if spec else None, "usual": dict(spec["usual"]) if spec else None,
               "sample_temperature": "none", "sample_usual": None}
    kept = facts.get("kept") if context else None
    if kind == "level":
        return {**reading, "target": None, "saved": _level_saved(kept, entries)}
    if kind == "sparge_water":
        # Brew Day works the sparge water out from it as the level after is set, so it's in the answer's unit or none.
        reading["level_before"] = ({"value": kept["value"], "text": volume_text(kept["value"], unit)}
                                   if kept is not None and kept["unit"] == unit else None)
    saved = standing_reading(entries, stage, "volume")
    return {**reading, "target": _volume_target(kind, stage, plan, unit),
            "saved": None if saved is None else _saved_entry(kind, saved)}


def _gravity_sample(choice: dict, setup: Optional[dict]) -> str:
    """Whether a gravity choice asks for the sample's temperature: always with a hydrometer, and with the refractometer
    only when the brewer's setup says it has no temperature compensation."""
    if choice["instrument"] == "hydrometer" or (setup or {}).get("temperature_compensation") == "no":
        return "asked"
    return "optional"


_TREATMENT_QTY = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*(g|grams?|mg|oz|ounces?|ml|milliliters?|millilitres?|l|liters?|litres?|tsp|tbsp|tablet|tablets|campden|item|items|pkg|pkgs|packet|packets|pack|packs)\b",
    re.IGNORECASE,
)
_UNIT_NORM = {
    "g": "g", "gram": "g", "grams": "g", "mg": "mg", "oz": "oz", "ounce": "oz", "ounces": "oz",
    "ml": "mL", "milliliter": "mL", "milliliters": "mL", "millilitre": "mL", "millilitres": "mL",
    "l": "L", "liter": "L", "liters": "L", "litre": "L", "litres": "L",
    "tsp": "tsp", "tbsp": "tbsp", "tablet": "tablet", "tablets": "tablet", "campden": "tablet",
    "item": "item", "items": "item",
    "pkg": "packet", "pkgs": "packet", "packet": "packet", "packets": "packet", "pack": "packet", "packs": "packet",
}


def _parse_amount_unit(amount_text: Optional[str], raw_amount, is_weight: bool = False, default_unit: str = "g"):
    """Parse a BeerXML amount_text (e.g. '5.00 g', '2.5 mL', '2 pkg') into (amount, unit)."""
    if isinstance(amount_text, str):
        m = _TREATMENT_QTY.match(amount_text)
        if m:
            try:
                val = float(m.group(1))
                if math.isfinite(val) and val > 0:
                    return round(val, 3), _UNIT_NORM[m.group(2).casefold()]
            except ValueError:
                pass
    if isinstance(raw_amount, (int, float)) and not isinstance(raw_amount, bool) and math.isfinite(raw_amount) and raw_amount > 0:
        if is_weight:
            return round(float(raw_amount) * 1000.0, 2), "g"
        return round(float(raw_amount), 2), default_unit
    return None, default_unit


def _entry_sg(data: dict) -> Optional[float]:
    """Convert a saved gravity entry's data to specific gravity, or None if invalid."""
    scale = data.get("scale")
    value = data.get("value")
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        return None
    if scale == "sg":
        return float(value) if 1.0 < value <= 1.3 else None
    if scale == "brix":
        try:
            est = refractometer_from_entry(data)["estimated_sg"]
            return est if 1.0 < est <= 1.3 else None
        except ValueError:
            return None
    if scale == "plato":
        if 0 < value <= 40:
            est = 1.0 + value / (258.6 - (value / 258.2) * 227.1)
            return est if 1.0 < est <= 1.3 else None
    return None


def preboil_gravity_check(entries, plan: Optional[dict], volume_unit: Optional[str]) -> Optional[dict]:
    """Compare recorded pre-boil volume + gravity against the recipe's planned OG and post-boil volume,
    returning projected OG and a concrete dilution / extra-boil / DME fix when off target by > 2 pts."""
    if not plan or not plan.get("og"):
        return None
    vol_entry = standing_reading(entries, "pre_boil", "volume")
    grav_entry = standing_reading(entries, "pre_boil", "gravity")
    if vol_entry is None or grav_entry is None:
        return None
    pre_sg = _entry_sg(grav_entry.data)
    if pre_sg is None:
        return None
    planned_og = float(plan["og"])
    if not (1.0 < planned_og <= 1.2):
        return None
    unit = volume_unit if volume_unit in VOLUME_UNITS else vol_entry.data.get("unit")
    if unit not in VOLUME_UNITS:
        return None
    pre_vol = _in_volume_unit(vol_entry.data["value"], vol_entry.data["unit"], unit)["value"]
    if not pre_vol or pre_vol <= 0:
        return None

    boil_l = plan.get("boil_litres")
    evap_pct = plan.get("evaporation_percent")
    boil_min = plan.get("boil_minutes")
    batch_l = plan.get("batch_litres")
    trub_l = plan.get("trub_chiller_loss_litres") or 0.0

    post_vol_l = None
    boil_off_rate_l_hr = LITRES_PER_US_GALLON  # ~1.0 gal/hr fallback
    if boil_l and evap_pct and boil_min and boil_l > 0 and evap_pct > 0 and boil_min > 0:
        boil_off_rate_l_hr = boil_l * (evap_pct / 100.0)
        post_vol_l = max(1.0, boil_l - boil_off_rate_l_hr * (boil_min / 60.0))
    elif batch_l and batch_l > 0:
        post_vol_l = batch_l + max(0.0, trub_l)
        if boil_l and boil_min and boil_l > post_vol_l and boil_min > 0:
            boil_off_rate_l_hr = max(0.5, (boil_l - post_vol_l) / (boil_min / 60.0))
    if not post_vol_l or post_vol_l <= 0:
        return None

    post_vol = post_vol_l if unit == "l" else post_vol_l / LITRES_PER_US_GALLON
    post_vol_gal = post_vol_l / LITRES_PER_US_GALLON
    try:
        actual_pts = gravity_points(pre_vol, pre_sg, unit)
    except ValueError:
        return None
    projected_og = 1.0 + actual_pts / (post_vol_gal * 1000.0)
    if not (1.0 < projected_og <= 1.3):
        return None
    delta_pts = int(round((projected_og - planned_og) * 1000.0))
    decimals = VOLUME_UNITS[unit]["decimals"]
    label = VOLUME_UNITS[unit]["label"]
    base = {
        "projected_og": round(projected_og, 3),
        "planned_og": round(planned_og, 3),
        "delta_points": delta_pts,
        "unit": unit,
        "unit_label": label,
    }
    if abs(delta_pts) <= 2:
        return {
            **base,
            "status": "on_target",
            "summary": f"Projected OG {projected_og:.3f} (on target for {planned_og:.3f}).",
        }
    if delta_pts > 2:
        water = dilution_water(post_vol, projected_og, planned_og, unit)
        return {
            **base,
            "status": "high",
            "dilution_water": round(water, decimals),
            "summary": (
                f"Projected OG {projected_og:.3f} (+{delta_pts} pts over {planned_og:.3f}) - "
                f"add {water:.{decimals}f} {label} water before boil."
            ),
        }
    extra_boil = boil_off_required(post_vol, projected_og, planned_og, unit)
    extra_boil_l = extra_boil if unit == "l" else extra_boil * LITRES_PER_US_GALLON
    extra_min = max(1, int(round((extra_boil_l / max(0.5, boil_off_rate_l_hr)) * 60.0)))
    dme_lb = dry_extract_pounds(post_vol, projected_og, planned_og, 44.0, unit)
    if unit == "l":
        dme_val, dme_unit, dme_txt = round(dme_lb * 453.59237), "g", f"{round(dme_lb * 453.59237)} g"
    else:
        dme_val, dme_unit, dme_txt = round(dme_lb, 2), "lb", f"{dme_lb:.2f} lb"
    return {
        **base,
        "status": "low",
        "boil_off_extra": round(extra_boil, decimals),
        "extra_minutes": extra_min,
        "dme_amount": dme_val,
        "dme_unit": dme_unit,
        "summary": (
            f"Projected OG {projected_og:.3f} ({abs(delta_pts)} pts under {planned_og:.3f}) - "
            f"boil ~{extra_min} min longer ({extra_boil:.{decimals}f} {label}) or add {dme_txt} DME."
        ),
    }


def _saved_additions(entries, stage: str, addition_type: str) -> list:
    gone = superseded_entries(entries)
    out = []
    for entry in entries:
        if entry.kind != "addition" or entry.entry_id in gone:
            continue
        data = entry.data
        if data.get("measurement_stage") == stage and data.get("addition_type") == addition_type:
            out.append(entry)
    return out


def _addition_saved_text(entry) -> str:
    data = entry.data
    amt = data["amount"]
    amt_str = f"{amt:g}" if isinstance(amt, (int, float)) else str(amt)
    base = f"{data['name']} {amt_str} {data['unit']}"
    if data.get("temperature") is not None and data.get("temperature_unit") in ("c", "f"):
        u = "°F" if data["temperature_unit"] == "f" else "°C"
        base += f" at {data['temperature']:g} {u}"
    return base


def planned_treatments(plan: Optional[dict], entries, stage: str = "strike_water") -> list:
    """Water salts and acids from the recipe file + any already-saved water treatments for `stage`.

    At `mash_start` (Mash Tun), treatments already recorded at `strike_water` (HLT) are omitted so only
    salts/acids held back from the HLT are offered for mash-tun dosing."""
    saved_entries = _saved_additions(entries, stage, "water")
    earlier_hlt = (
        {e.data["name"].casefold() for e in _saved_additions(entries, "strike_water", "water")}
        if stage == "mash_start" else set()
    )
    by_name = {}
    for e in saved_entries:
        by_name.setdefault(e.data["name"].casefold(), []).append(e)
    items = []
    used_ids = set()
    for misc in (plan or {}).get("water_treatments") or ():
        if stage == "mash_start" and misc["name"].casefold() in earlier_hlt:
            continue
        amt, unit = _parse_amount_unit(misc.get("amount_text"), misc.get("amount"), bool(misc.get("is_weight")), "g")
        matched = next((e for e in by_name.get(misc["name"].casefold(), ()) if e.entry_id not in used_ids), None)
        if matched:
            used_ids.add(matched.entry_id)
        items.append({
            "name": misc["name"],
            "amount": amt,
            "unit": unit,
            "amount_text": misc.get("amount_text") or "",
            "saved": None if matched is None else {
                "entry_id": matched.entry_id,
                "amount": matched.data["amount"],
                "unit": matched.data["unit"],
                "text": _addition_saved_text(matched),
            },
        })
    for e in saved_entries:
        if e.entry_id not in used_ids:
            items.append({
                "name": e.data["name"],
                "amount": e.data["amount"],
                "unit": e.data["unit"],
                "amount_text": "",
                "saved": {
                    "entry_id": e.entry_id,
                    "amount": e.data["amount"],
                    "unit": e.data["unit"],
                    "text": _addition_saved_text(e),
                },
            })
    return items


def planned_yeasts(plan: Optional[dict], entries) -> list:
    """Yeast strains from the recipe file + any already-saved yeast pitch additions at transfer."""
    saved_entries = _saved_additions(entries, "transfer", "yeast")
    by_name = {}
    for e in saved_entries:
        by_name.setdefault(e.data["name"].casefold(), []).append(e)
    items = []
    used_ids = set()
    for y in (plan or {}).get("yeasts") or ():
        name = y.get("name") or y.get("product_id") or "Yeast"
        amt, unit = _parse_amount_unit(y.get("amount_text"), None, False, "packet")
        if amt is None:
            amt = 1.0
        matched = next((e for e in by_name.get(name.casefold(), ()) if e.entry_id not in used_ids), None)
        if matched:
            used_ids.add(matched.entry_id)
        items.append({
            "name": name,
            "amount": amt,
            "unit": unit,
            "text": y.get("text") or name,
            "saved": None if matched is None else {
                "entry_id": matched.entry_id,
                "amount": matched.data["amount"],
                "unit": matched.data["unit"],
                "temperature": matched.data.get("temperature"),
                "temperature_unit": matched.data.get("temperature_unit"),
                "text": _addition_saved_text(matched),
            },
        })
    for e in saved_entries:
        if e.entry_id not in used_ids:
            items.append({
                "name": e.data["name"],
                "amount": e.data["amount"],
                "unit": e.data["unit"],
                "text": e.data["name"],
                "saved": {
                    "entry_id": e.entry_id,
                    "amount": e.data["amount"],
                    "unit": e.data["unit"],
                    "temperature": e.data.get("temperature"),
                    "temperature_unit": e.data.get("temperature_unit"),
                    "text": _addition_saved_text(e),
                },
            })
    return items


def reminder_answer(title: str, facts: dict, context: Optional[dict] = None, entries=()) -> dict:
    """One reminder in the answer to GET /api/brew-day/readings. facts are what its readings share: temperature_unit and
    volume_unit, the open brew's plan from its recipe file (recipe_plan in summary.py), the gravity choice to start in
    (chosen), the brewer's refractometer setup, and the level kept before the sparge (kept). Without a context there's
    no open log to save in."""
    reminder = READING_REMINDERS[title]
    stage = reminder["stage"]
    first = next(item["kind"] for item in reminder["readings"] if item["asked"])
    answer = {
        "title": title, "stage": stage, "stage_name": STAGE_NAMES[stage],
        "vessel": context["vessel"]["name"] if context and context["vessel"] else None,
        "vessel_problem": context["vessel_problem"] if context else None,
        "page": f"/#stage={stage}&focus={LINK_FOCUS[first]}",
        "readings": [_reading(item["kind"], item["asked"], stage, facts, context, entries)
                     for item in reminder["readings"]],
    }
    if stage == "pre_boil" and context is not None:
        check = preboil_gravity_check(entries, facts.get("plan"), facts.get("volume_unit"))
        if check is not None:
            answer["gravity_check"] = check
    elif stage in ("strike_water", "mash_start") and context is not None:
        items = planned_treatments(facts.get("plan"), entries, stage=stage)
        if items:
            answer["treatments"] = items
    elif stage == "transfer" and context is not None:
        items = planned_yeasts(facts.get("plan"), entries)
        if items:
            answer["yeasts"] = items
    return answer


def vessel_volumes(entries, kept: Optional[dict], unit: Optional[str]) -> list:
    """The newest volume read in each vessel that still stands in a brew log, newest first. For the open log, Brew Day
    shows it in place of CraftBeerPi's worked-out level for that vessel.

    Two kinds of reading count. One is every volume reading, except at Sparge water, where a volume is the water that
    went into the mash tun rather than what a vessel holds, and except a reference volume (basis "reference"), which
    wasn't read. The other is the HLT's levels around the sparge: the level BrewScribe is keeping before the sparge
    (kept), and the level after of a sparge water worked out from the two levels. A sparge water typed as one volume
    has no level, so it never counts.

    A reading counts for the kettle ID saved with it, else for its vessel's name. The newest is by the time it was
    read, to the millisecond, with the lowest ID on a tie, as standing_reading takes it; a correction keeps the time of
    the reading it corrects. Each is given in unit, the answer's volume unit, since Brew Day never converts, and as it
    was typed; in its own unit when unit is None.
    """

    def volume(reading, value, saved, stage, entry_id, read_at, source_id):
        return {"vessel_id": saved.get("vessel_id") or None, "vessel": saved["vessel"],
                **_in_volume_unit(value, saved["unit"], unit), "typed": {"value": value, "unit": saved["unit"]},
                "read_at": read_at, "stage": stage,
                "stage_name": STAGE_NAMES.get(stage, EARLIER_STAGE_NAMES.get(stage)),
                "title": _volume_title(reading, stage), "reading": reading, "entry_id": entry_id,
                "corrected": bool(saved.get("replaces")),
                "source": "brew_day" if source_id == BREW_DAY_SOURCE else "page"}

    gone = superseded_entries(entries)
    read = []
    for entry in entries:
        data = entry.data
        if entry.kind != "volume" or entry.entry_id in gone or data.get("basis", "observed") != "observed":
            continue
        stage = data.get("measurement_stage")
        if stage != SPARGE_WATER:
            read.append(volume("volume", data["value"], data, stage, entry.entry_id, entry.occurred_at,
                               entry.source_id))
        elif "level_after" in data:
            read.append(volume("level_after", data["level_after"], data, stage, entry.entry_id, entry.occurred_at,
                               entry.source_id))
    if kept is not None:
        read.append(volume("level_before", kept["value"], kept, SPARGE_WATER, kept["entry_id"], kept["given_at"],
                           kept.get("source_id")))
    newest = {}
    for item in sorted(read, key=lambda item: (-_instant_milliseconds(item["read_at"]), item["entry_id"])):
        newest.setdefault(("vessel_id", item["vessel_id"]) if item["vessel_id"] else ("vessel", item["vessel"]), item)
    return list(newest.values())


def _in_volume_unit(value, saved_unit: str, unit: Optional[str]) -> dict:
    """A volume's value, unit and words in the answer's volume unit: converted when it was saved in the other unit, and
    rounded to that unit's decimals, else exactly as saved; in its own unit when the answer has none."""
    if unit is None or saved_unit == unit:
        return {"value": value, "unit": saved_unit, "text": volume_text(value, saved_unit)}
    converted = value * LITRES_PER_US_GALLON if unit == "l" else value / LITRES_PER_US_GALLON
    value = round(converted, VOLUME_UNITS[unit]["decimals"])
    return {"value": value, "unit": unit, "text": volume_text(value, unit)}


def _volume_title(reading: str, stage: Optional[str]) -> Optional[str]:
    """The BrewScribe reminder that asks for a volume read in a stage: the sparge's two for the HLT's levels; else the
    first reminder that takes a volume in that stage, so a transfer volume gets the last reminder's title, not an older
    BrewScribe's. None in a stage no reminder asks for a volume in."""
    if reading != "volume":
        return LEVEL_BEFORE if reading == "level_before" else LEVEL_AFTER
    return next((title for title, reminder in READING_REMINDERS.items() if reminder["stage"] == stage
                 and any(item["kind"] == "volume" for item in reminder["readings"])), None)


def joined(words) -> str:
    """Words in a sentence: "a", "a and b", "a, b and c"."""
    words = list(words)
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def reading_receipt(entry) -> dict:
    """The answer to a pH sent on its own, from the entry as BrewScribe saved it, so sending it again gets the same
    one."""
    stage, vessel = entry.data["measurement_stage"], entry.data["vessel"]
    return {
        "entry_id": entry.entry_id, "day_id": entry.day_id, "stage": stage, "vessel": vessel,
        "text": f"{reading_text(entry.kind, entry.data['value'])} saved in BrewScribe ({STAGE_NAMES[stage]}, {vessel})",
    }


def saved_text(kind: str, entry) -> str:
    """A saved reading or addition in words, as Brew Day shows it: "pH 5.40", "1.048 SG", "6.40 gal", "Gypsum 5 g"."""
    data = entry.data
    if kind == "ph":
        return reading_text("ph", data["value"])
    if kind == "gravity":
        return gravity_text(data["value"], data["scale"])
    if kind == "addition":
        return _addition_saved_text(entry)
    return sparge_text(data) if kind == "sparge_water" else volume_text(data["value"], data["unit"])


def readings_receipt(entries: list, kinds: list, gravity_check: Optional[dict] = None) -> dict:
    """The answer to readings (and optional inline additions) saved together, from the entries as BrewScribe saved
    them, so sending them again gets the same one: each reading's words, and a sentence for Brew Day's log."""
    stage, vessel = entries[0].data["measurement_stage"], entries[0].data["vessel"]
    saved = [{"entry_id": entry.entry_id, "kind": kind, "text": saved_text(kind, entry)}
             for entry, kind in zip(entries, kinds)]
    words = [f"Sparge water {item['text']}" if item["kind"] == "sparge_water" else item["text"] for item in saved]
    receipt = {"day_id": entries[0].day_id, "stage": stage, "vessel": vessel, "saved": saved,
               "text": f"{joined(words)} saved in BrewScribe ({STAGE_NAMES[stage]}, {vessel})"}
    if gravity_check is not None:
        receipt["gravity_check"] = gravity_check
    return receipt


def level_receipt(day_id: str, level: dict) -> dict:
    """The answer to the HLT's level before the sparge, kept rather than saved, from the level as BrewScribe kept it."""
    text = level_text(level)
    return {"day_id": day_id, "stage": "sparge_water", "vessel": level["vessel"],
            "saved": [{"entry_id": level["entry_id"], "kind": "level", "text": text}],
            "text": f"{text} kept in BrewScribe until the level after ({STAGE_NAMES['sparge_water']}, {level['vessel']})"}
