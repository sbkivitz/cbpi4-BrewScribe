import {parseQuantity, QuantityError} from "./math.js";

/* Which recipe this is, for following it (recipe_identity in recipes.py): its name, and its steps' IDs, names and types
   in order. Not the steps' settings or states, nor the planned reference values: a strike temperature, a start time or
   a kettle can change while the recipe is brewed, and it's still the recipe being brewed. LOAD gives every step a new
   ID, so a recipe loaded again is another recipe. */
export function recipeIdentity(recipe) {
  if (!recipe || !Array.isArray(recipe.steps)) return "";
  return JSON.stringify({
    name: recipe.name || "",
    steps: recipe.steps.map(({id, name, type}) => ({id, name, type: type ?? null})),
  });
}

export function availableRecipe(recipe) {
  return !!recipe && Array.isArray(recipe.steps) && recipe.steps.length > 0;
}

/* Another brew begun in a log that already holds one: the newest "recipe finished" entry the server recorded, and the
   first step it then saw running. Null while no step has run since the recipe finished, as when the brewer is still
   reading the final volume and OG. Entries only on this device aren't the server's observations, so they don't count. */
export function brewAgain(entries) {
  const observed = entries.filter(entry => entry.kind === "step" && Number.isSafeInteger(entry.sequence))
    .sort((a, b) => a.sequence - b.sequence);
  const finished = observed.findLast(entry => entry.data?.event === "recipe_complete_observed");
  const started = finished && observed.find(entry => entry.sequence > finished.sequence &&
    entry.data?.event === "step_state_observed" && entry.data.step?.status === "A");
  return started ? {finished, started} : null;
}

export function recipeStepPhase(step) {
  const type = step?.type || "";
  if (["SpargeStep", "FlySpargeStep", "BatchSpargeStep", "LauterStep", "LauteringStep"].includes(type)) return "sparge";
  if (["MashOutStep", "MashoutStep"].includes(type)) return "mash_out";
  if (["MashInStep", "BoilStep", "WhirlpoolStep"].includes(type)) return undefined;
  const name = (step?.name || "").replace(/([a-z])([A-Z])/g, "$1 $2")
    .toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  if (/^(?:step \d+ )?(?:mash ?out|end of mash)(?: |$)/.test(name)) return "mash_out";
  if (type !== "HeatStep" && !/\b(?:water|heat|heating|prepare|preparation|salts|treatment)\b/.test(name) &&
      /^(?:step \d+ )?(?:(?:start|begin) )?(?:(?:fly|batch|continuous) )?(?:sparge|sparging|lauter|lautering|run ?off)(?: |$)/.test(name)) return "sparge";
}

export function currentRecipeContext(recipe, prompts = []) {
  if (!availableRecipe(recipe)) return {warning: "No brewing steps are available."};
  const active = recipe.steps.filter(step => step.status === "A");
  if (active.length > 1) return {warning: "More than one recipe step is active. Choose the worksheet you are recording."};
  if (recipe.steps.every(step => step.status === "D")) return {stage: "transfer", complete: true};
  const completed = recipe.steps.filter(step => step.status === "D");
  const step = active[0] || completed.at(-1) || recipe.steps.find(step => step.status === "I") || recipe.steps[0];
  const planned = !active.length && !completed.length;
  const index = recipe.steps.findIndex(item => item.id === step.id);
  const afterBoil = recipe.steps.slice(0, index).some(item => item.type === "BoilStep" && item.status === "D");
  const phase = !afterBoil && recipeStepPhase(step);
  let stage;
  // A running sparge opens Sparge water, as the HLT is read before the sparge pump starts; the runnings come next.
  if (phase === "sparge") stage = step.status === "D" ? "last_runnings" : "sparge_water";
  else if (phase === "mash_out") stage = "mash_end";
  // Heating the strike water before the first rest, BrewStart's HLT included, opens HLT water prep.
  else if (["HeatStep", "BrewStart"].includes(step.type)) {
    if (recipe.steps.slice(index + 1).some(item => item.type === "MashStep")) stage = "strike_water";
  } else if (step.type === "MashInStep" && planned) stage = "strike_water";
  else if (step.type === "MashStep") stage = step.status === "D" ? "mash_end" : "mash_start";
  else if (step.type === "BoilStep") stage = step.status === "D" ? "post_boil" : planned ? "pre_boil" : "boil";
  else if (afterBoil) stage = "post_boil";
  const matching = prompts.filter(prompt => prompt.kind === "step" && prompt.step_id === step.id &&
    prompt.recipe_name === recipe.name && !prompt.superseded_by);
  const prompt = [...matching].reverse().find(item => item.phase === step.status) || matching.at(-1);
  return {step, stage, prompt, planned};
}

export function stageRecipePrompt(recipe, prompts, stage) {
  if (!availableRecipe(recipe)) return undefined;
  const ids = new Set(recipe.steps.map(step => step.id));
  const matches = prompts.filter(prompt => prompt.kind === "step" && ids.has(prompt.step_id) &&
    prompt.recipe_name === recipe.name && !prompt.superseded_by &&
    (prompt.measurement_stage === stage || prompt.followup_stages?.includes(stage)));
  return matches.at(-1);
}

export function worksheetNavigation(stages, stage, recipe, step) {
  const index = stages.indexOf(stage);
  if (index >= 0) return {index, previous: stages[index - 1], next: stages[index + 1]};
  if (!step) return {index, next: stages[0]};
  let earlier = "strike_water";
  if (step.type !== "MashInStep") {
    const position = recipe?.steps?.findIndex(item => item.id === step.id) ?? -1;
    for (const prior of recipe?.steps?.slice(0, Math.max(0, position)) || []) {
      if (prior.type === "MashStep") earlier = "mash_end";
      else if (prior.type === "BoilStep") earlier = "post_boil";
    }
  }
  const anchor = Math.max(0, stages.indexOf(earlier));
  return {index, previous: stages[anchor], next: stages[anchor + 1]};
}

const hopNumber = "(?:\\d+\\s+\\d+\\s*\\/\\s*\\d+|\\d+\\s*\\/\\s*\\d+|(?:\\d+(?:\\.\\d+)?|\\.\\d+)(?:[eE][+-]?\\d+)?)";
const hopWeight = "(?:ounces?|oz|kilograms?|kg|grams?|g|pounds?|lbs?)";
const hopTextPattern = new RegExp(`^\\s*(${hopNumber})\\s*(${hopWeight})\\s+(.+?)\\s*$`, "i");
const anotherHopWeight = new RegExp(`${hopNumber}\\s*${hopWeight}\\b`, "i");
const finingTextPattern = new RegExp(`^\\s*(${hopNumber})\\s*(?:(tablets?)\\s+)?(whirl?floc)(?:\\s+(tablets?))?\\s*$`, "i");

export function parseRecipeAddition(text) {
  const raw = typeof text === "string" ? text.trim() : String(text ?? "");
  if (!/\bwhirl?floc\b/i.test(raw)) return {addition_type: "hops", ...parseRecipeHop(text)};
  const original = raw.length > 4096 ? raw.slice(0, 300) + "…" : raw;
  const matched = raw.length <= 4096 && raw.match(finingTextPattern);
  if (!matched) return {text: original, addition_type: "fining",
    error: "Whirlfloc is a fining measured in tablets. Enter the actual tablet count in additions; no weight conversion was made."};
  const quantity_input = `${matched[1]} ${matched[2] || matched[4] || "tablet"}`;
  try {
    return {text: raw, addition_type: "fining", name: "Whirlfloc", quantity_input,
      ...parseQuantity(quantity_input, "tablet")};
  } catch (error) {
    if (!(error instanceof QuantityError)) throw error;
    return {text: original, addition_type: "fining", error: error.message};
  }
}

export function parseRecipeHop(text) {
  const raw = typeof text === "string" ? text.trim() : String(text ?? "");
  if (raw.length > 4096) {
    return {text: raw.slice(0, 300) + "…", error: "This instruction is too long to separate safely. The full text remains in the recorded recipe."};
  }
  const match = raw.match(hopTextPattern);
  if (!match || match[3].length > 128 || anotherHopWeight.test(match[3]) || /[.!?]\s+\S/.test(match[3])) {
    return {text: raw, error: "Read the recipe instruction; a single hop name and explicit weight could not be separated."};
  }
  const quantity_input = `${match[1]} ${match[2]}`;
  try {
    const quantity = parseQuantity(quantity_input, undefined, {weightOnly: true});
    return {text: raw, name: match[3], quantity_input, ...quantity};
  } catch (error) {
    if (!(error instanceof QuantityError)) throw error;
    return {text: raw, error: error.message};
  }
}

export function recipeAdditionPlan(recipe) {
  const result = [];
  for (const step of recipe?.steps || []) {
    const add = (field, text, kind, instruction) => {
      if (text === null || text === undefined || !String(text).trim()) return;
      const rawTime = kind === "boil" ? step.props?.[field.replace(/_text$/, "")] : undefined;
      const recipeMinutes = (typeof rawTime === "number" || typeof rawTime === "string") &&
        /^\d+(?:\.\d+)?$/.test(String(rawTime).trim()) && Number.isFinite(Number(rawTime))
        ? Number(rawTime) : undefined;
      result.push({key: `${step.id}:${field}`, step_id: step.id, step_name: step.name,
        step_type: step.type, kind,
        ...(recipeMinutes !== undefined ? {recipe_minutes: recipeMinutes} : {}),
        instruction: instruction?.length > 500 ? instruction.slice(0, 500) + "…" : instruction,
        ...parseRecipeAddition(text)});
    };
    if (step.type === "BoilStep") {
      if (step.props?.First_Wort === true || /^yes$/i.test(String(step.props?.First_Wort))) {
        add("First_Wort_text", step.props?.First_Wort_text, "first_wort");
      }
      for (const field of Object.keys(step.props || {}).filter(key => /^Hop_\d+_text$/.test(key))
        .sort((a, b) => Number(a.split("_")[1]) - Number(b.split("_")[1]))) {
        add(field, step.props[field], "boil");
      }
    } else if (step.type === "NotificationStep" && /\bhops?\b/i.test(step.name || "")) {
      const instruction = step.props?.Notification;
      if (typeof instruction === "string") {
        const addition = instruction.match(/\badd\s+(.+)$/i);
        if (addition) add("Notification", addition[1].trim().replace(/[.!?]$/, ""), "post_boil", instruction);
      }
    }
  }
  return result;
}

export function recipeHopPlan(recipe) {
  return recipeAdditionPlan(recipe).filter(item => item.addition_type === "hops");
}

function additionsForStage(plan, stage, stepId) {
  const kind = stage === "boil" ? "boil" : stage === "post_boil" ? "post_boil"
    : ["first_runnings", "pre_boil"].includes(stage) ? "first_wort" : undefined;
  if (kind) {
    const relevant = plan.filter(item => item.kind === kind);
    const current = relevant.filter(item => item.step_id === stepId);
    return current.length ? current : relevant;
  }
  return !stage && stepId ? plan.filter(item => item.step_id === stepId) : [];
}

export function recipeHopsForStage(recipe, stage, stepId) {
  return additionsForStage(recipeHopPlan(recipe), stage, stepId);
}

export function recipeFiningsForStage(recipe, stage, stepId) {
  return additionsForStage(recipeAdditionPlan(recipe).filter(item => item.addition_type === "fining"), stage, stepId);
}
