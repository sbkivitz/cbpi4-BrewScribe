"""Observed recipe state, never recipe control or inferred measurements."""

import json
import re

from .recipe_reference import recipe_reference


STEP_STATES = {"I": "not started", "A": "active", "S": "stopped", "D": "done", "E": "error"}
# After LOAD from CraftBeerPi's Recipe Book, the brew steps' basic data may name the recipe's own BeerXML file
# (source_xml, relative to CraftBeerPi's config folder) and the recipe's NAME in it (source_xml_recipe). CraftBeerPi
# writes source_xml only in this form, which can't leave the config folder's recipes folder.
SOURCE_XML = re.compile(r"recipes/[A-Za-z0-9_-]+\.xml")


def source_fields(basic) -> dict:
    """{source_xml, source_xml_recipe} from basic data that has both as text, with source_xml in the form CraftBeerPi
    writes it; else {}. CraftBeerPi sets the two together or not at all."""
    path = basic.get("source_xml") if isinstance(basic, dict) else None
    name = basic.get("source_xml_recipe") if isinstance(basic, dict) else None
    if isinstance(path, str) and isinstance(name, str) and SOURCE_XML.fullmatch(path):
        return {"source_xml": path, "source_xml_recipe": name}
    return {}


def step_phase(step):
    kind = step.get("type") or ""
    if kind in {"SpargeStep", "FlySpargeStep", "BatchSpargeStep", "LauterStep", "LauteringStep"}:
        return "sparge"
    if kind in {"MashOutStep", "MashoutStep"}:
        return "mash_out"
    if kind in {"MashInStep", "BoilStep", "WhirlpoolStep"}:
        return None
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", step.get("name") or "")
    name = re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()
    if re.match(r"^(?:step \d+ )?(?:mash ?out|end of mash)(?: |$)", name):
        return "mash_out"
    if (kind != "HeatStep"
            and not re.search(r"\b(?:water|heat|heating|prepare|preparation|salts|treatment)\b", name)
            and re.match(r"^(?:step \d+ )?(?:(?:start|begin) )?(?:(?:fly|batch|continuous) )?"
                         r"(?:sparge|sparging|lauter|lautering|run ?off)(?: |$)", name)):
        return "sparge"
    return None


def recipe_state(value):
    if not isinstance(value, dict) or not isinstance(value.get("basic"), dict) or not isinstance(value.get("steps"), list):
        raise ValueError("CraftBeerPi did not return a brewing recipe")
    name = value["basic"].get("name") or ""
    if not isinstance(name, str) or len(name) > 256:
        raise ValueError("The CraftBeerPi recipe name is invalid")
    steps, seen = [], set()
    for source in value["steps"]:
        if not isinstance(source, dict):
            raise ValueError("The CraftBeerPi recipe contains an invalid step")
        for field in ("id", "name"):
            item = source.get(field)
            if not isinstance(item, str) or not item.strip() or len(item) > 128:
                raise ValueError(f"The recipe step {field} is invalid")
        status = source.get("status")
        if not isinstance(status, str) or status not in STEP_STATES or source["id"] in seen:
            raise ValueError("Recipe step IDs must be unique and states must be recognized")
        seen.add(source["id"])
        kind, props = source.get("type"), source.get("props", {})
        if kind is not None and (not isinstance(kind, str) or len(kind) > 128):
            raise ValueError("The recipe step type is invalid")
        if not isinstance(props, dict) or any(not isinstance(key, str) for key in props):
            raise ValueError("The recipe step properties are invalid")
        kettle = props.get("Kettle")
        if kettle not in (None, "") and (not isinstance(kettle, str) or len(kettle) > 128):
            raise ValueError("The recipe step kettle ID is invalid")
        steps.append({
            "id": source["id"], "name": source["name"], "type": kind, "status": status,
            "props": {key: item for key, item in props.items() if not key.startswith("_")},
        })
    result = {"name": name, "steps": steps, **source_fields(value["basic"])}
    reference, supplied = recipe_reference(value)
    if reference:
        result["reference_values"] = reference
    if supplied:
        result["reference_input"] = supplied
    # Detach host-owned properties and reject unsupported or nonfinite values.
    return json.loads(json.dumps(result, allow_nan=False))


def recipe_identity(recipe):
    """Which recipe a snapshot is, for following it (recipeIdentity in web/recipe.js): its name, and its steps' IDs,
    names and types in order. Not the steps' settings or states, nor the planned reference values: a strike
    temperature, a start time or a kettle can change while the recipe is brewed, and it's still the recipe being
    brewed. LOAD gives every step a new ID, so a recipe loaded again is another recipe."""
    return {
        "name": recipe["name"],
        "steps": [{"id": step["id"], "name": step["name"], "type": step.get("type")} for step in recipe["steps"]],
    }


def recipe_definition(recipe):
    """Everything a recipe snapshot plans: the name, the steps with their settings but without their states, and the
    planned reference values. A change in it is recorded when it's seen; only a change in recipe_identity makes it
    another recipe. Not the recipe's own BeerXML file (source_xml, source_xml_recipe): only LOAD changes that, and
    LOAD gives every step a new ID, so it never tells two recipes apart that the steps don't."""
    result = {
        "name": recipe["name"],
        "steps": [{key: value for key, value in step.items() if key != "status"} for step in recipe["steps"]],
    }
    for key in ("reference_values", "reference_input"):
        if key in recipe:
            result[key] = recipe[key]
    return result


def checkpoint(entry_id, recipe_name, step=None, *, recipe_steps=(), previous_status=None):
    if step is None:
        return {
            "prompt_id": entry_id, "recipe_name": recipe_name, "kind": "recipe_complete",
            "message": "CraftBeerPi marks the recipe done. Record any final readings, then close the brew log when you are ready.",
            "actions": ["close"],
        }
    prompt = {
        "prompt_id": entry_id, "recipe_name": recipe_name, "kind": "step",
        "step_id": step["id"], "step_name": step["name"], "phase": step["status"],
        "vessel_id": step["props"].get("Kettle") or None,
        "message": f"{step['name']} is marked {STEP_STATES[step['status']]}. Record the measurements, additions, or notes you want at this checkpoint.",
        "actions": ["volume", "gravity", "ph", "addition", "note"],
    }
    mash = [item for item in recipe_steps if item["type"] == "MashStep"]
    position = next((index for index, item in enumerate(recipe_steps) if item["id"] == step["id"]), 0)
    after_boil = any(item["type"] == "BoilStep" and item["status"] == "D" for item in recipe_steps[:position])
    phase = None if after_boil else step_phase(step)
    if phase == "sparge":
        # The HLT is read before the sparge pump starts, so a running sparge opens Sparge water first, with first and
        # last runnings after it. A finished sparge opens Last runnings.
        done = step["status"] == "D"
        prompt["measurement_stage"] = "last_runnings" if done else "sparge_water"
        prompt["followup_stages"] = ["first_runnings", "last_runnings"] if done else [
            "sparge_water", "first_runnings", "last_runnings"]
        prompt["message"] += (
            "" if done else " At Sparge water, read the HLT's level before the sparge starts and again when it ends."
        ) + (
            " Sparging/lautering: record first and last runnings in the receiving boil kettle."
            " Sample the incoming stream only once wort is flowing; the recipe label is not proof of flow."
            " If this imported step is still heating or resting the mash, use End of mash for that sample."
        )
    elif phase == "mash_out":
        prompt["measurement_stage"] = "mash_end"
        prompt["followup_stages"] = ["first_runnings", "last_runnings"]
        prompt["message"] += (
            " Check mash pH again before mash-out or transfer."
            " If mash-out has already begun, record the actual sampling time in Notes; no earlier time is inferred."
        )
    elif mash and step["id"] == mash[0]["id"] and step["status"] == "A" and previous_status in (None, "I"):
        prompt["measurement_stage"] = "mash_start"
        prompt["message"] += (
            " Early mash pH: take a reading about 15 minutes after the grain and water were mixed,"
            " not immediately at dough-in. This reminder is not a timed alarm;"
            " the observed step start does not establish when you mixed the grain."
        )
    elif mash and step["id"] == mash[-1]["id"] and all(item["status"] == "D" for item in mash):
        prompt["measurement_stage"] = "mash_end"
        prompt["followup_stages"] = ["first_runnings", "last_runnings"]
        prompt["message"] += (
            " End-of-mash pH: take a second reading before mash-out or transfer, if you have not advanced yet."
            " If you are entering an earlier sample, add its sampling time in Notes;"
            " the reading's timestamp remains the time you press Save."
            " During collection into the boil kettle, check first runnings and last runnings separately."
            " Sample the incoming wort stream, not the mixed kettle; check the last runnings while collection is still in progress."
        )
    elif step["type"] == "BoilStep":
        prompt["measurement_stage"] = "post_boil" if step["status"] == "D" else "boil"
        prompt["message"] += (
            " Record actual hop additions during the boil step. Use Before boil for pre-boil samples"
            " and Boil for additions made during this step; an active step alone does not prove a rolling boil."
        )
    elif step["type"] in ("HeatStep", "BrewStart"):
        # Heating the strike water before the first rest, BrewStart's HLT included: HLT water prep.
        first_mash = next((index for index, item in enumerate(recipe_steps) if item["type"] == "MashStep"), None)
        if first_mash is not None and any(item["id"] == step["id"] for item in recipe_steps[:first_mash]):
            prompt["measurement_stage"] = "strike_water"
    if prompt.get("measurement_stage") in {"mash_start", "mash_end"}:
        prompt["message"] += " Cool the sample to 68-77 F (20-25 C), record its temperature, and wait for a stable meter reading."
    return prompt
