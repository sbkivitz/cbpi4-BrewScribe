export const equipmentRoles = [
  {id: "hlt", name: "HLT / Hot Liquor Tank", aliases: ["hlt", "hot liquor tank"]},
  {id: "mash", name: "Mash Tun", aliases: ["mash tun"]},
  {id: "boil", name: "Boil Kettle", aliases: ["boil kettle"]},
];

const normalized = name => name.trim().toLowerCase().replace(/\s+/g, " ");
const unresolved = reason => ({id: "", reason});

export function stageRole(stage) {
  if (stage === "strike_water" || stage === "sparge_water") return "hlt";
  if (["mash", "mash_start", "mash_end"].includes(stage)) return "mash";
  if (["first_runnings", "last_runnings", "pre_boil", "boil", "post_boil", "transfer"].includes(stage)) return "boil";
}

export function vesselOptionLabel(vessel, vessels) {
  return vessels.filter(item => normalized(item.name) === normalized(vessel.name)).length > 1
    ? `${vessel.name} (${vessel.id})` : vessel.name;
}

export function recipeVessel({vessels, recipe, stage, prompt, stepId}) {
  // Sparge water comes from the HLT, whichever kettle the recipe's sparge step heats: the HLT's role decides it.
  if (stage === "sparge_water") return undefined;
  const steps = recipe?.steps || [];
  const contextStepId = prompt?.step_id || stepId;
  const linked = contextStepId && steps.find(step => step.id === contextStepId);
  if (contextStepId && (!linked || (prompt?.recipe_name && prompt.recipe_name !== recipe?.name))) {
    return unresolved("The linked reminder is not an available step of the current recipe. Choose the actual vessel; the reminder link has not been changed.");
  }
  let applicable, description;
  if (stage === "strike_water") {
    const firstMash = steps.findIndex(step => step.type === "MashStep");
    applicable = (firstMash < 0 ? [] : steps.slice(0, firstMash)).filter(step => step.type === "HeatStep");
    if (linked) applicable = applicable.filter(step => step.id === linked.id);
    description = "strike-water heating step before mash";
  } else if (stageRole(stage) === "mash" && linked && linked.type !== "MashStep" &&
      recipeStepPhase(linked) === "mash_out") {
    applicable = steps.slice(0, steps.indexOf(linked)).filter(step =>
      step.type === "MashStep" && recipeStepPhase(step) !== "sparge");
    description = "mash steps before mash-out (sample vessel, not the heating vessel)";
  } else if (stage === "post_boil" && linked?.props?.Kettle) {
    applicable = [linked];
    description = "linked after-boil step";
  } else {
    const role = stageRole(stage);
    const type = role === "mash" ? "MashStep" : role === "boil" ? "BoilStep" : undefined;
    applicable = type ? steps.filter(step => step.type === type) : linked ? [linked] : [];
    if (linked && !["first_runnings", "last_runnings", "post_boil", "transfer"].includes(stage)) {
      applicable = applicable.filter(step => step.id === linked.id);
    }
    description = ["first_runnings", "last_runnings"].includes(stage) ? "boil step (receiving kettle)"
      : stage === "transfer" ? "boil step (suggested transfer source)"
        : type === "MashStep" ? "actual mash step" : type === "BoilStep" ? "boil step" : "linked step";
  }
  if (!applicable.length) {
    return linked && !["first_runnings", "last_runnings", "transfer"].includes(stage)
      ? unresolved("The linked recipe step does not identify this stage's vessel. Choose the actual vessel.")
      : undefined;
  }
  const ids = new Set(applicable.map(step => step.props?.Kettle));
  if ([...ids].every(id => !id)) return undefined;
  if (ids.size !== 1 || ![...ids][0]) {
    return unresolved(`The recipe has ambiguous ${description} vessels. Choose the actual vessel.`);
  }
  const id = [...ids][0];
  return vessels.some(vessel => vessel.id === id)
    ? {id, source: "recipe", reason: `From the current recipe's ${description}.`}
    : unresolved(`The recipe's ${description} vessel is no longer configured. Choose the actual vessel.`);
}

export function defaultVessel({vessels, recipe, stage, prompt, stepId, roles = {}}) {
  const fromRecipe = recipeVessel({vessels, recipe, stage, prompt, stepId});
  if (fromRecipe) return fromRecipe;
  const role = equipmentRoles.find(item => item.id === stageRole(stage));
  if (!role) return unresolved("Choose the actual vessel for this entry; no stage role was assumed.");
  if (!roles || typeof roles !== "object" || Array.isArray(roles) ||
      Object.keys(roles).some(key => !equipmentRoles.some(item => item.id === key))) {
    return unresolved("Saved equipment roles are invalid. Review Equipment roles or choose the actual vessel.");
  }
  if (Object.hasOwn(roles, role.id)) {
    const id = roles[role.id];
    return typeof id === "string" && vessels.some(vessel => vessel.id === id)
      ? {id, source: "role", reason: `Your saved ${role.name} role on this browser.`}
      : unresolved(`Your saved ${role.name} role is no longer configured. Choose a vessel or update Equipment roles; no replacement was guessed.`);
  }
  const matches = vessels.filter(vessel => role.aliases.includes(normalized(vessel.name)));
  if (matches.length === 1) {
    return {id: matches[0].id, source: "name",
      reason: `Suggested ${role.name}: the only configured vessel matching this conventional name. Change it above if your setup differs.`};
  }
  return unresolved(matches.length > 1
    ? `More than one configured vessel matches ${role.name}. Choose the actual vessel or save its Equipment role.`
    : `No unique ${role.name} is identified. Choose the actual vessel or optionally save its Equipment role on this browser.`);
}
import {recipeStepPhase} from "./recipe.js";
