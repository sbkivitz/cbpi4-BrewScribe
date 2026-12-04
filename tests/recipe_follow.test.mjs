import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync} from "node:fs";
import {availableRecipe, brewAgain, currentRecipeContext, recipeIdentity, stageRecipePrompt, worksheetNavigation, recipeHopPlan, recipeHopsForStage, parseRecipeHop, parseRecipeAddition, recipeFiningsForStage, recipeStepPhase} from "../cbpi4_BrewScribe/web/recipe.js";

test("another brew is begun in a log once a step runs after the newest time its recipe ran to the end", () => {
  const step = (sequence, status, id = "rest") => ({entry_id: `s${sequence}`, sequence, kind: "step",
    data: {event: "step_state_observed", step: {id, name: id, status}}});
  const done = sequence => ({entry_id: `d${sequence}`, sequence, kind: "step",
    data: {event: "recipe_complete_observed", recipe_name: "Test recipe"}});
  const reading = sequence => ({entry_id: `r${sequence}`, sequence, kind: "ph", data: {value: 5.3}});
  // A brew still going, and one whose recipe finished while its final readings are taken: no other brew.
  assert.equal(brewAgain([step(1, "A"), step(2, "D"), reading(3)]), null);
  assert.equal(brewAgain([step(1, "A"), step(2, "D"), done(3), reading(4), step(5, "I")]), null);
  // A step running after the end is another brew; its first running step is the one answered for. Order of arrival
  // doesn't matter, only the server's sequence.
  const again = brewAgain([step(7, "A", "boil"), done(3), step(1, "A"), step(6, "A"), step(5, "I")]);
  assert.deepEqual([again.finished.entry_id, again.started.entry_id], ["d3", "s6"]);
  // Only the newest end counts: a brew begun after an earlier end, which ran to the end in turn, isn't asked about.
  assert.equal(brewAgain([done(3), step(4, "A"), done(5)]), null);
  assert.equal(brewAgain([done(3), step(4, "A"), done(5), step(6, "A")]).started.entry_id, "s6");
  // An entry only on this device has no sequence and isn't one of the server's observations.
  assert.equal(brewAgain([done(3), {...step(4, "A"), sequence: undefined, pending: true}]), null);
});

test("shared phase cases recognize sparge aliases and types, not hot water preparation or temperature guesses", () => {
  const cases = JSON.parse(readFileSync(new URL("./recipe_phase_cases.json", import.meta.url), "utf8"));
  for (const {phase, ...step} of cases) assert.equal(recipeStepPhase(step), phase ?? undefined, JSON.stringify(step));
});

test("recipe timing distinguishes repeated additions without changing dose or slot identity", () => {
  const recipe = {steps: [{id: "boil", name: "Boil", type: "BoilStep", props: {
    Hop_1: 15, Hop_1_text: "2 oz Citra", Hop_2: "5", Hop_2_text: "2 oz Citra",
    Hop_3: 0, Hop_3_text: "1 oz Cascade",
  }}]};
  const plan = recipeHopPlan(recipe);
  assert.deepEqual(plan.map(item => item.recipe_minutes), [15, 5, 0]);
  assert.deepEqual(plan.map(item => item.key), ["boil:Hop_1_text", "boil:Hop_2_text", "boil:Hop_3_text"]);
  assert.deepEqual(plan.map(item => item.quantity_input), ["2 oz", "2 oz", "1 oz"]);
  for (const value of [undefined, null, "", " ", true, -1, "later", Infinity]) {
    recipe.steps[0].props.Hop_1 = value;
    assert.equal(recipeHopPlan(recipe)[0].recipe_minutes, undefined);
  }
});

test("an imported Sparge MashStep opens Sparge water, then last runnings once done, without rewriting old prompts", () => {
  const recipe = {name: "Imported multi-rest", steps: [
    {id: "protein", name: "Protein rest", type: "MashStep", status: "D"},
    {id: "sacc", name: "Saccharification", type: "MashStep", status: "D"},
    {id: "sparge", name: "Sparge", type: "MashStep", status: "A", props: {Temp: 168, Kettle: "mash"}},
    {id: "boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "bk"}},
  ]};
  const prompt = {kind: "step", prompt_id: "legacy", step_id: "sparge",
    recipe_name: recipe.name, phase: "A", measurement_stage: "mash_start"};
  const old = structuredClone(prompt);
  // The HLT is read before the sparge pump starts; First runnings is the stage after Sparge water.
  assert.equal(currentRecipeContext(recipe, [prompt]).stage, "sparge_water");
  assert.deepEqual(worksheetNavigation(stages, "sparge_water"), {index: 3, previous: "mash_end", next: "first_runnings"});
  assert.deepEqual(prompt, old);
  recipe.steps[2].status = "D";
  assert.equal(currentRecipeContext(recipe).stage, "last_runnings");
  recipe.steps[3].status = "A";
  assert.equal(currentRecipeContext(recipe).stage, "boil");
  const afterBoil = {steps: [{id: "b", type: "BoilStep", status: "D"},
    {id: "transfer", name: "Runoff to receiver", type: "NotificationStep", status: "A"}]};
  assert.equal(currentRecipeContext(afterBoil).stage, "post_boil");
});

test("Whirlfloc is a fining in tablets even in the recipe's mixed Hop_N slots", () => {
  for (const [raw, amount] of [["1 Whirlfloc Tablet", 1], ["2 Whirfloc Tablets", 2],
    ["1/2 tablet Whirlfloc", .5], ["1 1/2 Whirlfloc tablets", 1.5], [".5 Whirlfloc", .5]]) {
    const parsed = parseRecipeAddition(raw);
    assert.equal(parsed.name, "Whirlfloc");
    assert.equal(parsed.amount, amount);
    assert.equal(parsed.unit, "tablet");
    assert.equal(parsed.addition_type, "fining");
  }
  for (const raw of ["1 g Whirlfloc", "1 Whirlfloc plus 2 tablets", "Whirlfloc", "0 Whirlfloc Tablet"]) {
    const parsed = parseRecipeAddition(raw);
    assert.equal(parsed.addition_type, "fining");
    assert.ok(parsed.error);
  }
  const r = {steps: [{id: "boil", type: "BoilStep", name: "Boil", props: {
    Hop_1_text: "3 oz Citra", Hop_2_text: "1 Whirlfloc Tablet",
  }}]};
  assert.deepEqual(recipeHopsForStage(r, "boil").map(item => item.name), ["Citra"]);
  const fining = recipeFiningsForStage(r, "boil")[0];
  assert.equal(fining.name, "Whirlfloc");
  assert.equal(fining.unit, "tablet");
  assert.equal(fining.key, "boil:Hop_2_text");
});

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

const stages = ["strike_water", "mash_start", "mash_end", "sparge_water", "first_runnings", "last_runnings", "pre_boil", "boil", "post_boil", "transfer"];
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
    {index: -1, previous: "mash_end", next: "sparge_water"});
});

const recipe = () => ({name: "Pale ale", steps: [
  {id: "heat", name: "Heat", type: "HeatStep", status: "I", props: {Kettle: "hlt"}},
  {id: "mash", name: "Mash", type: "MashStep", status: "I", props: {Kettle: "mash"}},
  {id: "boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "bk"}},
]});
test("recipe identity ignores live statuses and settings changed while brewing, but not another recipe", () => {
  const first = recipe(), changed = recipe();
  changed.steps[0].status = "A";
  assert.equal(recipeIdentity(first), recipeIdentity(changed));
  // A strike temperature, a start time, a kettle or a planned target changed in CraftBeerPi leaves it the same recipe
  Object.assign(changed.steps[0].props, {Kettle: "other", Temp: 167.5, StartTime: "10:45"});
  assert.equal(recipeIdentity(first), recipeIdentity(changed));
  assert.equal(recipeIdentity(first), recipeIdentity({...recipe(), reference_values: {mash_ph_target: 5.2}}));
  // Which BeerXML file a Recipe Book recipe came from doesn't make it another recipe, as recipe_identity agrees
  assert.equal(recipeIdentity({...first, source_xml: "recipes/pale-ale.xml", source_xml_recipe: "Pale ale"}),
    recipeIdentity(first));
  // Another name, a step added, removed, renamed, retyped or moved, or new step IDs from LOAD, is another recipe
  const others = [
    {...recipe(), name: "Stout"},
    {...recipe(), steps: [...recipe().steps, {id: "cool", name: "Cool", type: "CooldownStep", status: "I", props: {}}]},
    {...recipe(), steps: recipe().steps.slice(1)},
    {...recipe(), steps: recipe().steps.map((step, index) => index ? step : {...step, name: "Strike"})},
    {...recipe(), steps: recipe().steps.map((step, index) => index ? step : {...step, type: "BrewStart"})},
    {...recipe(), steps: [...recipe().steps].reverse()},
    {...recipe(), steps: recipe().steps.map(step => ({...step, id: `${step.id}-loaded`}))},
  ];
  for (const other of others) assert.notEqual(recipeIdentity(other), recipeIdentity(first));
});
test("a loaded idle recipe starts with its planned strike-water worksheet", () => {
  const next = currentRecipeContext(recipe());
  assert.equal(next.stage, "strike_water");
  assert.equal(next.planned, true);
  assert.equal(next.prompt, undefined);
});
test("BrewStart heating the HLT before the mash opens HLT water prep", () => {
  const r = {name: "Ready by", steps: [
    {id: "start", name: "BrewStart", type: "BrewStart", status: "A", props: {}},
    {id: "in", name: "MashIn", type: "MashInStep", status: "I", props: {Kettle: "mash"}},
    {id: "mash", name: "Mash", type: "MashStep", status: "I", props: {Kettle: "mash"}},
  ]};
  assert.equal(currentRecipeContext(r).stage, "strike_water");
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
