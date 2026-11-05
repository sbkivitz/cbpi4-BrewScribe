import assert from "node:assert/strict";
import test from "node:test";
import {availableRecipe, currentRecipeContext, recipeIdentity, stageRecipePrompt, worksheetNavigation, recipeHopPlan, recipeHopsForStage, parseRecipeHop} from "../cbpi4_BrewScribe/web/recipe.js";

test("actual CraftBeerPi hop text supplies names and explicit weights, never reminder timer values", () => {
  const r = {name: "Hop plan", steps: [{id: "boil", name: "Boil Step", type: "BoilStep", status: "A", props: {
    Hop_1: 15, Hop_1_text: "6.00 oz Willamette", Hop_2: 5, Hop_2_text: "3.00 oz Citra",
    Hop_3: null, Hop_3_text: null, Timer: 90, First_Wort: "No", First_Wort_text: "1 oz Unused",
  }}]};
  const before = structuredClone(r), plan = recipeHopsForStage(r, "boil", "boil");
  assert.deepEqual(plan.map(({name, amount, unit, quantity_input}) => ({name, amount, unit, quantity_input})), [
    {name: "Willamette", amount: 6, unit: "oz", quantity_input: "6.00 oz"},
    {name: "Citra", amount: 3, unit: "oz", quantity_input: "3.00 oz"},
  ]);
  assert.deepEqual(r, before);
  assert.deepEqual(recipeHopsForStage(r, "mash_start"), []);
});
test("explicit first-wort and named whirlpool hop instructions remain separate plans", () => {
  const r = {steps: [
    {id: "boil", name: "Boil", type: "BoilStep", props: {First_Wort: "Yes", First_Wort_text: "1/2 oz Mosaic"}},
    {id: "whirlpool", name: "Whirlpool Hop", type: "NotificationStep",
      props: {Notification: "Cool down to 176 F. Then add 1.50 oz Calypso."}},
    {id: "other", name: "Water instruction", type: "NotificationStep",
      props: {Notification: "Then add 1 oz Gypsum."}},
  ]};
  assert.equal(recipeHopPlan(r).length, 2);
  assert.equal(recipeHopsForStage(r, "pre_boil")[0].amount, .5);
  assert.equal(recipeHopsForStage(r, "post_boil", "whirlpool")[0].name, "Calypso");
  assert.equal(recipeHopsForStage(r, "post_boil")[0].quantity_input, "1.50 oz");
});
test("unclear recipe hop text remains visible instead of inventing a weight or splitting a blend", () => {
  for (const text of ["Citra", "15 Citra", "6 fl oz Citra", "6 oz Willamette and 3 oz Citra", "0 g Citra"]) {
    const parsed = parseRecipeHop(text);
    assert.equal(parsed.text, text);
    assert.ok(parsed.error);
    assert.equal(parsed.name, undefined);
  }
  assert.equal(parseRecipeHop("25 g Motueka").amount, 25);
  assert.equal(parseRecipeHop("1/2 oz Citra").amount, .5);
  assert.ok(parseRecipeHop("9".repeat(5000) + " oz Citra").error);
});
test("two same-named planned additions are not silently deduplicated", () => {
  const r = {steps: [{id: "b", name: "Boil", type: "BoilStep",
    props: {Hop_1: 15, Hop_1_text: "2 oz Citra", Hop_2: 5, Hop_2_text: "2 oz Citra"}}]};
  const plan = recipeHopPlan(r);
  assert.equal(plan.length, 2);
  assert.notEqual(plan[0].key, plan[1].key);
});

const stages = ["strike_water", "mash_start", "mash_end", "first_runnings", "last_runnings", "pre_boil", "boil", "post_boil", "transfer"];
test("a running dough-in still has earlier strike and later mash recording worksheets", () => {
  const step = {id: "in", name: "MashIn", type: "MashInStep", status: "A"};
  const r = {name: "Already running", steps: [step]};
  assert.equal(currentRecipeContext(r).stage, undefined);
  assert.deepEqual(worksheetNavigation(stages, undefined, r, step),
    {index: -1, previous: "strike_water", next: "mash_start"});
  assert.equal(currentRecipeContext(r).stage, undefined);
});
test("all manual worksheet boundaries and a general entry use the same arrow model", () => {
  for (const [index, stage] of stages.entries()) {
    assert.deepEqual(worksheetNavigation(stages, stage),
      {index, previous: stages[index - 1], next: stages[index + 1]});
  }
  assert.deepEqual(worksheetNavigation(stages), {index: -1, next: "strike_water"});
});
test("unfamiliar recipe steps permit manual navigation without inventing their current stage", () => {
  const step = {id: "custom", name: "Custom instruction", type: "CustomStep", status: "A"};
  const r = {name: "Custom", steps: [{id: "m", type: "MashStep", status: "D"}, step]};
  assert.equal(currentRecipeContext(r).stage, undefined);
  assert.deepEqual(worksheetNavigation(stages, undefined, r, step),
    {index: -1, previous: "mash_end", next: "first_runnings"});
});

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
