import assert from "node:assert/strict";
import test from "node:test";
import {availableRecipe, currentRecipeContext, recipeIdentity, stageRecipePrompt} from "../cbpi4_BrewScribe/web/recipe.js";

const recipe = () => ({name: "Pale ale", steps: [
  {id: "heat", name: "Heat", type: "HeatStep", status: "I", props: {Kettle: "hlt"}},
  {id: "mash", name: "Mash", type: "MashStep", status: "I", props: {Kettle: "mash"}},
  {id: "boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "bk"}},
]});
test("recipe identity ignores live statuses but not definition, vessel or water changes", () => {
  const first = recipe(), changed = recipe();
  changed.steps[0].status = "A";
  assert.equal(recipeIdentity(first), recipeIdentity(changed));
  changed.steps[0].props.Kettle = "other";
  assert.notEqual(recipeIdentity(first), recipeIdentity(changed));
  const facts = {...recipe(), reference_values: {ions_ppm: {chloride: 150, sulfate: 75}}};
  assert.notEqual(recipeIdentity(first), recipeIdentity(facts));
  assert.equal(recipeIdentity(facts), recipeIdentity({...facts, reference_values: {ions_ppm: {sulfate: 75, chloride: 150}}}));
});
test("a loaded idle recipe starts with its planned strike-water worksheet", () => {
  const next = currentRecipeContext(recipe());
  assert.equal(next.stage, "strike_water");
  assert.equal(next.planned, true);
  assert.equal(next.prompt, undefined);
});
test("active and completed steps choose prospective worksheets, not fabricated completion", () => {
  const r = recipe();
  r.steps[0].status = "D"; r.steps[1].status = "A";
  assert.equal(currentRecipeContext(r).stage, "mash_start");
  r.steps[1].status = "D";
  assert.equal(currentRecipeContext(r).stage, "mash_end");
  r.steps[2].status = "A";
  assert.equal(currentRecipeContext(r).stage, "boil");
  r.steps[2].status = "D";
  assert.deepEqual(currentRecipeContext(r), {stage: "transfer", complete: true});
});
test("actual MashIn and unfamiliar steps remain named recipe contexts without invented manual stages", () => {
  const r = {name: "Real profile", steps: [{id: "in", name: "Dough in", type: "MashInStep", status: "A", props: {Kettle: "mash"}}]};
  assert.equal(currentRecipeContext(r).step.id, "in");
  assert.equal(currentRecipeContext(r).stage, undefined);
  r.steps[0].status = "I";
  assert.equal(currentRecipeContext(r).stage, "strike_water");
});
test("ambiguous active states are explicit rather than choosing an arbitrary step", () => {
  const r = recipe(); r.steps[0].status = r.steps[1].status = "A";
  assert.match(currentRecipeContext(r).warning, /More than one/);
  assert.equal(availableRecipe({name: "Empty", steps: []}), false);
});
test("automatic reminder association uses a real matching prompt and never another recipe", () => {
  const r = recipe(); r.steps[1].status = "A";
  const prompts = [
    {prompt_id: "other", kind: "step", step_id: "mash", recipe_name: "Other", phase: "A", measurement_stage: "mash_start"},
    {prompt_id: "actual", kind: "step", step_id: "mash", recipe_name: "Pale ale", phase: "A", measurement_stage: "mash_start"},
  ];
  assert.equal(currentRecipeContext(r, prompts).prompt.prompt_id, "actual");
  assert.equal(stageRecipePrompt(r, prompts, "mash_start").prompt_id, "actual");
  assert.equal(stageRecipePrompt(r, prompts, "last_runnings"), undefined);
});
