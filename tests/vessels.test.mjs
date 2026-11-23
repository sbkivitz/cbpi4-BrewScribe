import assert from "node:assert/strict";
import test from "node:test";
import {defaultVessel, recipeVessel, stageRole, vesselOptionLabel} from "../cbpi4_BrewScribe/web/vessels.js";

const vessels = [{id: "h", name: "HLT"}, {id: "m", name: "Mash Tun"}, {id: "b", name: "Boil Kettle"}];
const resolve = (stage, extra = {}) => defaultVessel({vessels, stage, ...extra});
const step = (id, type, kettle) => ({id, type, props: {Kettle: kettle}});

test("recipe-free conventional defaults include legacy mash and honest boil-source transfer", () => {
  for (const [stage, id] of Object.entries({
    strike_water: "h", mash: "m", mash_start: "m", mash_end: "m", sparge_water: "h",
    first_runnings: "b", last_runnings: "b", pre_boil: "b", boil: "b", post_boil: "b", transfer: "b",
  })) {
    assert.equal(resolve(stage).id, id, stage);
    assert.equal(resolve(stage).source, "name");
    assert.match(resolve(stage).reason, /only configured/);
  }
  assert.equal(resolve(undefined).id, "");
  assert.equal(stageRole("made-up"), undefined);
});

test("name matching is exact after case and whitespace normalization, never fuzzy or first-of-many", () => {
  assert.equal(resolve("strike_water", {vessels: [{id: "x", name: "  HOT  liquor tank  "}]}).id, "x");
  assert.equal(resolve("boil", {vessels: [{id: "x", name: "Boil Kettle backup"}]}).id, "");
  for (const duplicate of [[...vessels, {id: "h2", name: "Hot Liquor Tank"}],
    [...vessels, {id: "h2", name: "hlt"}]]) {
    assert.equal(resolve("strike_water", {vessels: duplicate}).id, "");
    assert.match(resolve("strike_water", {vessels: duplicate}).reason, /More than one/);
  }
  assert.match(vesselOptionLabel(vessels[0], [...vessels, {id: "h2", name: "HLT"}]), /\(h\)/);
});

test("explicit browser roles outrank names, survive rename, but never rebind a stale ID", () => {
  assert.equal(resolve("strike_water", {roles: {hlt: "m"}}).id, "m");
  assert.equal(resolve("strike_water", {roles: {hlt: "gone"}}).id, "");
  assert.equal(resolve("strike_water", {vessels: [{id: "h", name: "Copper A"}], roles: {hlt: "h"}}).id, "h");
  for (const roles of [null, [], {hlt: ["h"]}, {hlt: ""}, {unknown: "h"}]) {
    assert.equal(resolve("strike_water", {roles}).id, "");
  }
});

test("current direct-heated recipe strike and mash targets precede roles and conventional names", () => {
  const recipe = {name: "Direct", steps: [step("heat", "HeatStep", "m"),
    step("mash", "MashStep", "b"), step("boil", "BoilStep", "h")]};
  assert.equal(resolve("strike_water", {recipe, roles: {hlt: "h"}}).id, "m");
  for (const stage of ["mash", "mash_start", "mash_end"]) assert.equal(resolve(stage, {recipe}).id, "b");
  for (const stage of ["first_runnings", "last_runnings", "pre_boil", "boil", "post_boil", "transfer"]) {
    assert.equal(resolve(stage, {recipe}).id, "h");
  }
  assert.match(resolve("transfer", {recipe}).reason, /source/);
  assert.match(resolve("first_runnings", {recipe}).reason, /receiving/);
  assert.equal(resolve("strike_water", {recipe: {steps: [step("mash", "MashStep", "b")]}}).id, "h");
});

test("sparge water comes from the HLT's role, whichever kettle the recipe's sparge step heats", () => {
  const recipe = {name: "Sparge", steps: [step("mash", "MashStep", "m"), {...step("sparge", "MashStep", "m"), name: "Sparge"},
    step("boil", "BoilStep", "b")]};
  const prompt = {recipe_name: "Sparge", step_id: "sparge"};
  assert.equal(recipeVessel({vessels, recipe, stage: "sparge_water", prompt}), undefined);
  assert.equal(resolve("sparge_water", {recipe, prompt, stepId: "sparge"}).id, "h");
  assert.equal(resolve("sparge_water", {recipe, prompt, roles: {hlt: "b"}}).id, "b");
});

test("a stale captured prompt target cannot override its current step, and runnings ignore the mash source", () => {
  const recipe = {name: "Current", steps: [step("mash", "MashStep", "m"), step("boil", "BoilStep", "b")]};
  const prompt = {recipe_name: "Current", step_id: "mash", vessel_id: "h"};
  assert.equal(resolve("mash_start", {recipe, prompt}).id, "m");
  assert.equal(resolve("first_runnings", {recipe, prompt}).id, "b");
  assert.equal(resolve("mash_start", {recipe, prompt: {...prompt, recipe_name: "Old"}}).id, "");
  assert.equal(resolve("mash_start", {recipe, prompt: {...prompt, step_id: "gone"}}).id, "");
});

test("ambiguous or removed recipe targets block lower-tier fallback, missing targets permit it", () => {
  for (const steps of [[step("b1", "BoilStep", "b"), step("b2", "BoilStep", "h")],
    [step("b1", "BoilStep", "gone")], [step("b1", "BoilStep", "b"), step("b2", "BoilStep", undefined)]]) {
    assert.equal(resolve("boil", {recipe: {steps}, roles: {boil: "b"}}).id, "");
  }
  assert.equal(resolve("boil", {recipe: {steps: [step("b1", "BoilStep", undefined)]}}).id, "b");
  assert.equal(recipeVessel({vessels, recipe: {steps: []}, stage: "mash"}), undefined);
});

test("after-boil hop notification without a kettle uses the unambiguous recipe boil vessel", () => {
  const recipe = {name: "Whirlpool", steps: [step("boil", "BoilStep", "h"),
    {id: "hops", type: "NotificationStep", props: {Notification: "Add 1.50 oz Calypso"}}]};
  const prompt = {recipe_name: "Whirlpool", step_id: "hops"};
  const result = resolve("post_boil", {recipe, prompt, roles: {boil: "b"}});
  assert.equal(result.id, "h");
  assert.equal(result.source, "recipe");
  for (const kettle of ["b", "gone", undefined]) {
    const changed = structuredClone(recipe);
    changed.steps.splice(1, 0, step("second-boil", "BoilStep", kettle));
    assert.equal(resolve("post_boil", {recipe: changed, prompt}).id, "");
  }
  assert.equal(resolve("post_boil", {recipe, prompt: {...prompt, recipe_name: "Old"}}).id, "");
});

test("explicit whirlpool stand kettle precedes boil target; stale targets never silently rebind", () => {
  const recipe = {name: "Whirlpool", steps: [step("boil", "BoilStep", "b"),
    step("stand", "WhirlpoolStandStep", "h")]};
  const prompt = {recipe_name: "Whirlpool", step_id: "stand"};
  assert.equal(resolve("post_boil", {recipe, prompt}).id, "h");
  recipe.steps[1].props.Kettle = "gone";
  assert.equal(resolve("post_boil", {recipe, prompt, roles: {boil: "b"}}).id, "");
});

test("mash-out heating uses the actual mash sample vessel, not an HLT heating target", () => {
  const recipe = {name: "Heated mash-out", steps: [
    step("rest", "MashStep", "m"), {...step("out", "HeatStep", "h"), name: "Mash-out"},
    step("boil", "BoilStep", "b"),
  ]};
  assert.equal(resolve("mash_end", {recipe, stepId: "out"}).id, "m");
  assert.equal(resolve("mash_end", {recipe, prompt: {recipe_name: recipe.name, step_id: "out"}}).id, "m");
  assert.equal(resolve("first_runnings", {recipe, stepId: "out"}).id, "b");
  recipe.steps[0].props.Kettle = "gone";
  assert.equal(resolve("mash_end", {recipe, stepId: "out"}).id, "");
});
