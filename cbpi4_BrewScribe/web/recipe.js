function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])]));
  }
  return value;
}

export function recipeIdentity(recipe) {
  if (!recipe || !Array.isArray(recipe.steps)) return "";
  const definition = {
    name: recipe.name || "",
    steps: recipe.steps.map(({id, name, type, props}) => ({id, name, type: type ?? null, props: props || {}})),
  };
  for (const key of ["reference_values", "reference_input"]) {
    if (recipe[key] !== undefined) definition[key] = recipe[key];
  }
  return JSON.stringify(canonical(definition));
}

export function availableRecipe(recipe) {
  return !!recipe && Array.isArray(recipe.steps) && recipe.steps.length > 0;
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
  let stage;
  if (step.type === "HeatStep") {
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
