// Only browser_runner.py's private origin: no controller or user records.
import * as storage from "/storage.js";
import {chooseWorksheet, currentStage, finishBrewDay} from "/__tests__/stages.js";
const $ = id => document.getElementById(id);
let db, checks = 0, dayId, confirmedId;
const protectedEntries = [];
const check = (condition, message) => { checks++; if (!condition) throw new Error(message); };
const state = () => storage.localState(db);
const manual = async () => (await state()).entries.filter(entry => ["volume", "gravity", "ph", "addition", "note"].includes(entry.kind));
const wait = async (condition, message) => {
  window.brewscribeTestPhase = message;
  const until = performance.now() + 20000;
  while (performance.now() < until) {
    if (await condition()) return;
    await new Promise(resolve => setTimeout(resolve, 40));
  }
  throw new Error(`${message}; ${$("error").textContent}; ${$("recipe-link-status").textContent}`);
};
const input = (id, value) => {
  $(id).value = value;
  $(id).dispatchEvent(new Event("input", {bubbles: true}));
  $(id).dispatchEvent(new Event("change", {bubbles: true}));
};
const synced = async () => !(await state()).commands.length && $("status").textContent.startsWith("BrewScribe server: connected.") &&
  $("status").getAttribute("aria-busy") === "false";
const shown = id => !!$(id)?.checkVisibility();
const label = id => document.querySelector(`label[for="${id}"]`).textContent;
// Sparge water's words, as the brewer reads them.
const spargeGuidance = "Read the HLT's level before the sparge starts and again when it ends. BrewScribe saves the difference as the sparge water.";
const beforeOnly = "Save now and BrewScribe keeps this level until the sparge ends. Then add the level after the sparge here or in Brew Day.";
const notLower = "The level after the sparge should be lower than before it. If water went into the HLT during the sparge, type the sparge volume instead.";
const keptThere = "Your unsaved fields in Sparge water are kept there.";
const keptLevel = "Unsaved in Sparge water: HLT level before the sparge, 10.0 US gal.";
// The way back to Sparge water from another stage, beside the line naming its unsaved level.
const backToSparge = () => [...$("other-drafts").querySelectorAll("button")]
  .find(button => button.getAttribute("aria-label") === "Go to Sparge water");
const recipe = {basic: {name: "Once-confirmed recipe"}, steps: [
  {id: "dough", name: "Dough in", type: "MashInStep", status: "I", props: {Kettle: "recipe-mash"}},
  {id: "rest", name: "Mash rest", type: "MashStep", status: "I", props: {Kettle: "recipe-mash"}},
  {id: "boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "recipe-bk"}},
  {id: "whirlpool", name: "Whirlpool", type: "WaitStep", status: "I", props: {Kettle: "recipe-bk"}},
]};
async function host(value) {
  const response = await fetch("/__tests__/host", {method: "POST",
    headers: {"Content-Type": "application/json"}, body: JSON.stringify({recipe: value, vessels: [
      {id: "recipe-hlt", name: "HLT"}, {id: "recipe-mash", name: "Mash Tun"}, {id: "recipe-bk", name: "Boil Kettle"},
    ]})});
  check(response.ok, "Private recipe fixture update failed");
  window.dispatchEvent(new Event("online"));
  await wait(async () => {
    const saved = await state();
    return saved.recipe?.name === value.basic.name &&
      saved.recipe.steps.every((step, index) => step.status === value.steps[index].status) &&
      $("start-recipe-label").textContent.includes(value.basic.name) && await synced();
  }, "Current recipe did not refresh");
}
async function save(form = "entry-form") {
  const before = new Set((await manual()).map(entry => entry.entry_id));
  $(form).requestSubmit();
  await wait(async () => (await manual()).some(entry => !before.has(entry.entry_id)) && await synced(), "Confirmed reading was not saved");
  const fresh = (await manual()).filter(entry => !before.has(entry.entry_id));
  check(fresh.every(entry => entry.data.recipe_link_id === confirmedId), "A prospective entry lost its once-confirmed recipe");
  protectedEntries.push(...fresh.map(entry => ({entry_id: entry.entry_id, data: entry.data})));
  return fresh;
}
// loaded-after-start's recipe with its two steps in the given states, for running it again (brew-again).
const todayRun = statuses => ({basic: {name: "Today's recipe"}, steps: [
  {id: "today-rest", name: "Saccharification", type: "MashStep", status: statuses[0], props: {Kettle: "recipe-mash", Temp: 154}},
  {id: "today-boil", name: "Boil", type: "BoilStep", status: statuses[1], props: {Kettle: "recipe-bk"}},
]});
const asked = () => !!$("new-brew").checkVisibility();
const ended = async () => (await state()).entries.filter(entry => entry.day_id === dayId &&
  entry.data?.event === "recipe_complete_observed").length;
// Waits for the server's observations of CraftBeerPi to reach the page, asking it to sync now and then.
async function observed(condition, message) {
  let nudged = 0;
  await wait(async () => {
    if (performance.now() - nudged > 400) { nudged = performance.now(); window.dispatchEvent(new Event("online")); }
    return await condition() && await synced();
  }, message);
}
export async function runRecipeCase(name) {
  db ||= await storage.openDatabase("brewscribe:/");
  if (name === "initial-and-progress") {
    await host(recipe);
    check(!$("start-recipe-panel").hidden && $("start-use-recipe").checked &&
      $("start-recipe-label").textContent.includes(recipe.basic.name), "Start does not display its one-time recipe confirmation");
    $("start-form").requestSubmit();
    await wait(async () => currentStage() === "strike_water" && await synced(), "Confirmed idle recipe did not start at strike water");
    let saved = await state();
    dayId = saved.selected; confirmedId = saved.recipeLinks[dayId]?.entry_id;
    // A blank name defaults to the recipe's name and the short date ("Example IPA · Nov 12").
    check(!!confirmedId && !saved.recipeLinks[dayId].pending && saved.days[0].name.startsWith(`${recipe.basic.name} · `) &&
      $("vessel").value === "recipe-hlt" && !(await manual()).length, "Recipe confirmation/default name/vessel was missing or invented a measurement");
    $("volume-range").closest(".reading-adjustment").querySelectorAll("button")[1].click();
    const volume = Number($("volume").value);
    check(volume > 0 && !(await manual()).length, "Direct nudge needed typing or autosaved");
    const first = (await save())[0];
    check(first.data.measurement_stage === "strike_water" && first.data.value === volume &&
      !first.data.recipe_prompt_id, "Planned strike invented a reminder or lost its actual value");
    recipe.steps[0].status = "A"; await host(recipe);
    await wait(() => $("stage-title").textContent === "Dough in", "Actual MashInStep was not followed by name");
    check($("vessel").value === "recipe-mash" && $("recipe-link-status").textContent.includes("automatically"),
      "Dough-in did not follow its actual recipe vessel without another confirmation");
    $("ph-range").closest(".reading-adjustment").querySelectorAll("button")[1].click();
    const dough = (await save())[0];
    check(!dough.data.measurement_stage && !Object.hasOwn(dough.data, "temperature"),
      "Generic dough-in invented a manual stage or sample temperature");
    recipe.steps[0].status = "D"; recipe.steps[1].status = "A"; await host(recipe);
    await wait(() => currentStage() === "mash_start", "Recipe progression needed another manual reminder link");
    $("gravity-range").closest(".reading-adjustment").querySelectorAll("button")[1].click();
    await save();
    input("addition-name", "Water"); input("amount", "1 L"); await save("addition-form");
    input("ph", "5.32");
    recipe.steps[1].status = "D"; recipe.steps[2].status = "A"; await host(recipe);
    check(currentStage() === "mash_start" && $("ph").value === "5.32" &&
      $("vessel").value === "recipe-mash" && $("recipe-link-status").textContent.includes("Unsaved fields keep you on this stage"),
      "A recipe poll moved the brewer's unfinished mash sample");
    const mash = (await save())[0];
    check(mash.data.measurement_stage === "mash_start" && !!mash.data.recipe_prompt_id,
      "The old unfinished sample lost its actual reminder/stage");
    await wait(() => currentStage() === "boil" && $("vessel").value === "recipe-bk",
      "Following did not resume after the unfinished sample was saved");
    const remote = await (await fetch(`/api/days/${dayId}?after_sequence=999999`)).json();
    check(remote.recipe_link.entry_id === confirmedId && !remote.entries.length,
      "Another client cannot recover the confirmation from an incremental snapshot");
  } else if (name === "manual-and-change") {
    await chooseWorksheet("first_runnings");
    await wait(async () => (await state()).selectedContexts[dayId]?.follow_recipe === false, "Manual worksheet override was not remembered");
    await host(recipe);
    check(currentStage() === "first_runnings" && !$("follow-current-step").hidden,
      "Recipe polling overrode an explicit worksheet choice");
    $("follow-current-step").click();
    await wait(() => currentStage() === "boil" && $("follow-state").dataset.state === "following",
      "Follow recipe did not go back to CraftBeerPi's current step");
    // A stage chosen by hand stays open until CraftBeerPi moves to its next step; then BrewScribe
    // follows the recipe again, with no button to press.
    await chooseWorksheet("first_runnings");
    await wait(async () => (await state()).selectedContexts[dayId]?.follow_recipe === false, "The second hand-chosen stage was not remembered");
    recipe.steps[2].status = "D"; recipe.steps[3].status = "A"; await host(recipe);
    await wait(() => currentStage() === "post_boil" && $("follow-state").dataset.state === "following" &&
      $("follow-current-step").hidden, "BrewScribe did not follow the recipe again when CraftBeerPi moved to its next step");
    input("note", "Actual whirlpool observation");
    await save("note-form");
    const changed = {basic: {name: "Replacement recipe"}, steps: [
      {id: "unfamiliar", name: "Named unfamiliar step", type: "CustomStep", status: "A", props: {Kettle: "recipe-mash"}},
    ]};
    await host(changed);
    check(!$("confirm-recipe").hidden && $("recipe-link-status").textContent.includes("different recipe") &&
      (await state()).recipeLinks[dayId].entry_id === confirmedId, "A different profile was silently adopted");
    $("confirm-recipe").click();
    await wait(async () => (await state()).recipeLinks[dayId]?.entry_id !== confirmedId && await synced(),
      "Existing log could not confirm the replacement recipe once");
    confirmedId = (await state()).recipeLinks[dayId].entry_id;
    await wait(() => $("stage-title").textContent === "Named unfamiliar step" && $("vessel").value === "recipe-mash",
      "An unfamiliar current step was disguised as a guessed manual stage");
    input("note", "Actual custom-step observation"); await save("note-form");
    for (const original of protectedEntries) check(JSON.stringify((await manual()).find(entry =>
      entry.entry_id === original.entry_id)?.data) === JSON.stringify(original.data), "Reconfirmation rewrote an existing entry");
    changed.steps.push({...changed.steps[0], id: "second", name: "Other active step"});
    await host(changed);
    $("confirm-recipe").click();
    await wait(async () => $("recipe-link-status").textContent.includes("More than one") && await synced(), "Multiple active steps were guessed instead of explained");
    check($("follow-current-step").disabled, "Ambiguous following is actionable as an arbitrary step");
    const beforePause = (await state()).recipeLinks[dayId].entry_id;
    $("stop-following").click();
    await wait(async () => (await state()).selectedContexts[dayId]?.follow_recipe === false, "Following did not pause");
    check((await state()).recipeLinks[dayId].entry_id === beforePause &&
      (await state()).recipeLinks[dayId].recipe !== null, "Pausing following unlinked the recipe");
    $("unlink-recipe").click();
    await wait(async () => (await state()).recipeLinks[dayId]?.recipe === null && await synced(), "Explicit unlink was not a durable shared receipt");
    input("note", "Manual after stop"); const before = new Set((await manual()).map(entry => entry.entry_id));
    $("note-form").requestSubmit();
    await wait(async () => (await manual()).length === before.size + 1 && await synced(), "Manual note after stopping was not saved");
    check(!(await manual()).find(entry => !before.has(entry.entry_id)).data.recipe_link_id, "Stopping following silently tagged new manual entries with an old recipe");
  } else if (name === "auto-sparge") {
    finishBrewDay();
    await wait(async () => !$("start-panel").hidden && await synced(), "Previous private log did not close");
    const imported = {basic: {name: "Imported multi-rest sparge"}, steps: [
      {id: "protein", name: "Protein rest", type: "MashStep", status: "D", props: {Kettle: "recipe-mash"}},
      {id: "sacc", name: "Saccharification", type: "MashStep", status: "A", props: {Kettle: "recipe-mash", Timer: 40}},
      {id: "sparge", name: "Sparge", type: "MashStep", status: "I", props: {Kettle: "recipe-mash", Temp: 168, Timer: 40}},
      {id: "boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "recipe-bk"}},
    ]};
    await host(imported);
    $("start-use-recipe").checked = true;
    $("start-form").requestSubmit();
    // The title is BrewScribe's stage; the recipe's own name for the rest sits under it.
    await wait(async () => $("stage-title").textContent === "2 · Early mash" &&
      $("stage-position").textContent === "CraftBeerPi step: Saccharification" && await synced(), "Current named rest is not recognizable");
    dayId = (await state()).selected;
    confirmedId = (await state()).recipeLinks[dayId].entry_id;
    input("ph", "5.32");
    imported.steps[1].status = "D"; imported.steps[2].status = "A";
    await host(imported);
    check($("ph").value === "5.32" && $("vessel").value === "recipe-mash" &&
      currentStage() === "mash_start" && $("stage-position").textContent === "CraftBeerPi is at Sparge",
      "Sparge detection moved an unfinished mash sample or called it the current recipe step");
    await save();
    // The HLT is read before the sparge pump starts, so a running Sparge step opens Sparge water, at the HLT, first.
    await wait(() => currentStage() === "sparge_water" && $("stage-title").textContent === "4 · Sparge water" &&
      $("vessel").value === "recipe-hlt", "A running Sparge step did not open Sparge water at the HLT");
    check($("stage-position").textContent === "CraftBeerPi step: Sparge" && $("runnings-guidance").hidden &&
      $("stage-guidance").textContent === spargeGuidance && !$("ph-usual-range").textContent,
      "Sparge water lost its guidance, showed the runnings guidance or showed the mash pH target");
    // The HLT's two levels come first, each named in full on its own, with no sliders and no example numbers.
    check($("volume-legend").textContent === "Sparge water" && $("volume-vessel").textContent.startsWith("From HLT") &&
      shown("level-before") && shown("level-after") && !shown("volume") && $("sparge-level-legend").textContent === "HLT level" &&
      label("level-before") === "HLT level before the sparge (US gal)" && label("level-after") === "HLT level after the sparge (US gal)" &&
      ["level-before", "level-after"].every(id => !$(id).value && !$(id).placeholder) &&
      !$("sparge-levels").querySelector('input[type="range"]') && !shown("sparge-line") && shown("sparge-type-volume") &&
      !shown("flow-trend") && !shown("flow-help"), "Sparge water doesn't ask for the HLT's levels first, each named in full");
    input("level-before", "10.0");
    check($("sparge-line").textContent === beforeOnly && shown("sparge-line"),
      "The level before on its own doesn't say it waits in this tab for the level after");
    // Moving on to First runnings keeps the level before at Sparge water, with a way back to it.
    $("next-stage").click();
    await wait(() => currentStage() === "first_runnings" && $("stage-title").textContent === "5 · First runnings" &&
      $("vessel").value === "recipe-bk", "Next from Sparge water did not open First runnings at the receiving boil kettle");
    check($("context-status").textContent === keptThere && $("other-drafts").textContent.startsWith(keptLevel) &&
      backToSparge()?.checkVisibility() && !$("runnings-guidance").hidden,
      "First runnings didn't say the level before is kept at Sparge water, with a way back, or hid its guidance");
    input("gravity", "3.2");
    const first = (await save())[0];
    check(first.data.measurement_stage === "first_runnings" && first.data.vessel_id === "recipe-bk" &&
      !!first.data.recipe_prompt_id, "First runnings lost its actual context or used the mash source");
    check(backToSparge()?.checkVisibility(), "Saving at First runnings hid the way back to the level before");
    backToSparge().click();
    await wait(() => currentStage() === "sparge_water" && $("level-before").value === "10.0",
      "Go there didn't bring back the level before at Sparge water");
    check($("context-status").textContent === "Your unsaved fields here are back." && $("sparge-line").textContent === beforeOnly,
      "Back at Sparge water, the page didn't say the level before is back");
    input("level-after", "4.6");
    check($("sparge-line").textContent === "Sparge water 5.4 US gal: 10.0 before the sparge less 4.6 after.",
      "The sparge water wasn't worked out from the two levels as they were typed");
    const water = (await save())[0];
    check(water.kind === "volume" && water.data.value === 5.4 && water.data.level_before === 10 && water.data.level_after === 4.6 &&
      water.data.unit === "us_gal" && water.data.basis === "observed" && water.data.vessel === "HLT" &&
      water.data.vessel_id === "recipe-hlt" && water.data.measurement_stage === "sparge_water" && !!water.data.recipe_prompt_id,
      `Sparge water wasn't saved as the HLT's levels and their difference: ${JSON.stringify(water.data)}`);
    await wait(() => /^Last saved here: 5\.4 US gal \(HLT 10\.0 → 4\.6\), \d{1,2}:\d{2} [AP]M$/.test($("volume-last").textContent),
      "Last saved here doesn't give the sparge water with the HLT's levels");
    const row = [...$("entries").children].find(item => item.dataset.entryId === water.entry_id);
    check(row?.querySelector(".entry-data").textContent === "Sparge water from HLT: 5.4 US gal (HLT 10.0 → 4.6)" &&
      $("save-status-brief").textContent.includes("5.4 US gal from HLT · Sparge water") &&
      !$("level-before").value && !$("level-after").value && !shown("sparge-line"),
      "Recent activity or the receipt wrote the sparge water as what the HLT holds, or the levels stayed typed");
    $("next-stage").click();
    await wait(() => currentStage() === "first_runnings", "First runnings cannot be selected after Sparge water");
    $("next-stage").click();
    await wait(() => currentStage() === "last_runnings", "Last runnings cannot be selected next");
    imported.steps[2].status = "D"; imported.steps[3].status = "A";
    await host(imported);
    // A stage chosen by hand stays open only until CraftBeerPi's next step.
    await wait(() => currentStage() === "boil", "CraftBeerPi's next step did not end the hand-chosen last-runnings stage");
    for (const saved of [first, water]) {
      check(JSON.stringify((await manual()).find(entry => entry.entry_id === saved.entry_id).data) === JSON.stringify(saved.data),
        "Recipe progress relabelled an already saved sparge reading");
    }
  } else if (name === "reminder-stage-until-next-step") {
    // RECORD on a reminder and Brew Day's #stage= links both open a stage this way.
    finishBrewDay();
    await wait(async () => !$("start-panel").hidden && await synced(), "Sparge log did not finish normally");
    const linked = {basic: {name: "Reminder stage links"}, steps: [
      {id: "rest", name: "Saccharification", type: "MashStep", status: "A", props: {Kettle: "recipe-mash"}},
      {id: "sparge", name: "Sparge", type: "MashStep", status: "I", props: {Kettle: "recipe-mash"}},
      {id: "boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "recipe-bk"}},
    ]};
    await host(linked);
    $("start-use-recipe").checked = true;
    $("start-form").requestSubmit();
    await wait(async () => currentStage() === "mash_start" && await synced(), "The running rest was not followed");
    dayId = (await state()).selected;
    confirmedId = (await state()).recipeLinks[dayId].entry_id;
    const context = async () => (await state()).selectedContexts[dayId] || {};
    location.hash = "#stage=mash_start&focus=ph";
    await wait(() => document.activeElement === $("ph") && !location.hash, "A link to the stage shown did not put the cursor in pH");
    check((await context()).follow_recipe !== false && $("recipe-link-status").textContent.includes("automatically"),
      "A link to the stage already shown paused recipe following");
    location.hash = "#stage=mash_end&focus=ph";
    await wait(() => currentStage() === "mash_end" && document.activeElement === $("ph") && !location.hash,
      "The end-of-mash link did not open End of mash with the cursor in pH");
    let saved = await context();
    check(saved.follow_recipe === false && saved.follow_after_step === "rest" && !$("stop-following").disabled &&
      !$("follow-current-step").hidden && $("recipe-link-status").textContent.includes("next step"),
      "The link's pause does not wait for CraftBeerPi's next step");
    await host(linked);
    check(currentStage() === "mash_end", "A recipe poll on the same step left the linked stage");
    input("ph", "5.41");
    linked.steps[0].status = "D"; linked.steps[1].status = "A"; await host(linked);
    check(currentStage() === "mash_end" && $("ph").value === "5.41" && $("recipe-link-status").textContent.includes("Unsaved fields keep you on this stage"),
      "CraftBeerPi's next step moved an unfinished end-of-mash reading");
    const reading = (await save())[0];
    check(reading.kind === "ph" && reading.data.measurement_stage === "mash_end", "The end-of-mash reading lost its stage");
    // CraftBeerPi's next step is the sparge, so following resumes at Sparge water, where the HLT is read first.
    await wait(() => currentStage() === "sparge_water", "Following did not resume at Sparge water after the save");
    saved = await context();
    check(saved.follow_recipe === true && !Object.hasOwn(saved, "follow_after_step"), "Resumed following kept the link's pause");
    // A redraw that read storage just before a stage is chosen must not undo the choice by putting the page back on
    // CraftBeerPi's step. Going offline redraws at once, so Next lands in that gap every time.
    window.dispatchEvent(new Event("offline"));
    $("next-stage").click();
    await wait(async () => currentStage() === "first_runnings" && (await context()).follow_after_step === "sparge",
      "Next during a redraw didn't keep First runnings until the step after Sparge");
    window.dispatchEvent(new Event("online"));
    await wait(synced, "BrewScribe didn't reconnect after the redraw check");
    check(currentStage() === "first_runnings" && (await context()).follow_recipe === false,
      "The next refresh took the page off the chosen First runnings");
    $("follow-current-step").click();
    await wait(async () => currentStage() === "sparge_water" && (await context()).follow_recipe === true,
      "Follow recipe didn't go back to Sparge water");
    location.hash = "#stage=pre_boil";
    await wait(async () => currentStage() === "pre_boil" && !location.hash && (await context()).follow_after_step === "sparge",
      "The before-boil link did not wait for the step after Sparge");
    $("stop-following").click();
    await wait(async () => { const now = await context(); return now.follow_recipe === false && !Object.hasOwn(now, "follow_after_step"); },
      "Pause automatic following did not keep the linked stage for good");
    linked.steps[1].status = "D"; linked.steps[2].status = "A"; await host(linked);
    check(currentStage() === "pre_boil" && $("recipe-link-status").textContent.includes("Not following the recipe"),
      "CraftBeerPi's next step overrode the brewer's own pause");
    $("follow-current-step").click();
    await wait(() => currentStage() === "boil", "Follow did not return to the running boil");
  } else if (name === "sparge-held") {
    // The HLT's level before the sparge, typed on its own: kept while the recipe moves on and while finishing is
    // considered, with the way back to it in sight. Then levels that don't go down, and the volume typed instead.
    finishBrewDay();
    await wait(async () => !$("start-panel").hidden && await synced(), "The reminder-link log did not finish normally");
    const held = {basic: {name: "Sparge water held"}, steps: [
      {id: "rest", name: "Saccharification", type: "MashStep", status: "D", props: {Kettle: "recipe-mash"}},
      {id: "sparge", name: "Sparge", type: "MashStep", status: "A", props: {Kettle: "recipe-mash"}},
      {id: "boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "recipe-bk"}},
    ]};
    await host(held);
    $("start-use-recipe").checked = true;
    $("start-form").requestSubmit();
    await wait(async () => currentStage() === "sparge_water" && $("vessel").value === "recipe-hlt" && await synced(),
      "A brew started at a running Sparge step did not open Sparge water at the HLT");
    dayId = (await state()).selected;
    confirmedId = (await state()).recipeLinks[dayId].entry_id;
    // While the level after is still being typed nothing is said; once its box is left, the note is at its box, and
    // Save keeps both levels unsaved.
    input("level-before", "10.0");
    $("level-after").value = "10.5";
    $("level-after").dispatchEvent(new Event("input", {bubbles: true}));
    check(!shown("level-after-error") && $("level-after").getAttribute("aria-invalid") !== "true",
      "A level after the sparge was called wrong while it was still being typed");
    input("level-after", "10.5");
    check(shown("level-after-error") && $("level-after-error").textContent === notLower &&
      $("level-after").getAttribute("aria-invalid") === "true" &&
      $("level-after").getAttribute("aria-describedby").split(" ").includes("level-after-error") && !shown("sparge-line"),
      "A level after the sparge that isn't lower wasn't said at its box");
    const count = (await manual()).length;
    $("entry-form").requestSubmit();
    await wait(() => $("level-after-error").textContent === `Not saved: ${notLower}`, "Save didn't refuse levels that don't go down");
    check((await manual()).length === count && $("level-before").value === "10.0" && $("level-after").value === "10.5",
      "Refused levels were saved or lost");
    // The volume typed instead: one box, named for the sparge water, and a way back to the levels as they were.
    $("sparge-type-volume").click();
    check(!shown("sparge-levels") && shown("volume") && document.activeElement === $("volume") &&
      label("volume") === "Sparge water into the mash tun (US gal)" && shown("sparge-use-levels") && !shown("level-after-error"),
      "Type the sparge volume instead didn't show one box for the sparge water");
    $("sparge-use-levels").click();
    check(shown("level-before") && document.activeElement === $("level-before") && $("level-before").value === "10.0" &&
      $("level-after").value === "10.5" && shown("level-after-error"), "Going back to the levels lost them");
    input("level-after", "");
    check(!shown("level-after-error") && $("level-after").getAttribute("aria-invalid") !== "true" &&
      $("sparge-line").textContent === beforeOnly, "Emptying the level after left its error or lost the line for the level before");
    // CraftBeerPi moves on to the boil: the unsaved level keeps the page at Sparge water.
    held.steps[1].status = "D"; held.steps[2].status = "A";
    await host(held);
    check(currentStage() === "sparge_water" && $("level-before").value === "10.0" &&
      $("follow-state").textContent === "Recipe moved on: unsaved fields keep you here" &&
      $("recipe-link-status").textContent.includes("Unsaved fields keep you on this stage") && $("sparge-line").textContent === beforeOnly,
      "The recipe moving on took the page off the unsaved level before");
    // Finish brew day… names the unsaved level, and Cancel keeps it.
    const unsaved = "Typed in this tab but not saved: the HLT's level before the sparge at Sparge water. Finishing won't save it.";
    for (const where of ["sparge_water", "boil"]) {
      if (where === "boil") {
        $("follow-current-step").click();
        await wait(() => currentStage() === "boil", "Follow recipe didn't go on to the boil");
        check($("context-status").textContent === keptThere && $("other-drafts").textContent.startsWith(keptLevel) &&
          backToSparge()?.checkVisibility(), "At the boil, the page didn't name the level kept at Sparge water, with a way back");
      }
      $("close").click();
      check($("finish-dialog").open && $("finish-unsaved").textContent === unsaved,
        `Finish brew day… at ${where} didn't name the unsaved level: ${$("finish-unsaved").textContent}`);
      $("finish-cancel").click();
      await wait(() => !$("finish-dialog").open, "Cancel didn't close Finish brew day…");
      check(currentStage() === where && (await state()).days.find(day => day.day_id === dayId).status !== "finished",
        "Cancelling Finish brew day… moved the page or finished the brew");
    }
    backToSparge().click();
    await wait(() => currentStage() === "sparge_water" && $("level-before").value === "10.0",
      "Go there didn't bring back the level before at Sparge water");
    // A sparge volume typed instead is saved as the volume alone, and empties the level typed before it.
    $("sparge-type-volume").click();
    input("volume", "5.5");
    const typed = (await save())[0];
    check(typed.kind === "volume" && typed.data.value === 5.5 && typed.data.unit === "us_gal" &&
      typed.data.measurement_stage === "sparge_water" && typed.data.vessel_id === "recipe-hlt" && typed.data.basis === "observed" &&
      !Object.hasOwn(typed.data, "level_before") && !Object.hasOwn(typed.data, "level_after"),
      `A typed sparge volume wasn't saved as the volume alone: ${JSON.stringify(typed.data)}`);
    await wait(() => /^Last saved here: 5\.5 US gal, \d{1,2}:\d{2} [AP]M$/.test($("volume-last").textContent),
      "Last saved here doesn't give the typed sparge water");
    check(currentStage() === "sparge_water" && !$("volume").value && !$("level-before").value && !backToSparge(),
      "Saving the typed sparge water left a level typed or moved the page");
    $("sparge-use-levels").click();
    check(shown("level-before") && !$("level-before").value && !$("level-after").value && !shown("sparge-line"),
      "Back at the levels after a save, a level or its line was still there");
  } else if (name === "loaded-after-start") {
    // The log is started first, linked to the recipe CraftBeerPi still has from the last brew, all done; today's is
    // loaded after. Nothing has happened with the old one, so BrewScribe follows today's without asking.
    finishBrewDay();
    await wait(async () => !$("start-panel").hidden && await synced(), "Sparge log did not finish normally");
    const last = {basic: {name: "Last brew's recipe"}, steps: [
      {id: "last-rest", name: "Mash rest", type: "MashStep", status: "D", props: {Kettle: "recipe-mash"}},
      {id: "last-boil", name: "Boil", type: "BoilStep", status: "D", props: {Kettle: "recipe-bk"}},
    ]};
    await host(last);
    $("start-use-recipe").checked = true;
    $("start-form").requestSubmit();
    await wait(async () => { const now = await state(); return !!now.recipeLinks[now.selected]?.entry_id && await synced(); },
      "The log did not start linked to the recipe CraftBeerPi had");
    dayId = (await state()).selected;
    const first = (await state()).recipeLinks[dayId].entry_id;
    const today = {basic: {name: "Today's recipe"}, steps: [
      {id: "today-rest", name: "Saccharification", type: "MashStep", status: "I", props: {Kettle: "recipe-mash", Temp: 152}},
      {id: "today-boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "recipe-bk"}},
    ]};
    await host(today);
    await wait(async () => (await state()).recipeLinks[dayId]?.recipe?.name === today.basic.name && $("confirm-recipe").hidden,
      "A recipe loaded before anything happened with the log's recipe was not followed");
    confirmedId = (await state()).recipeLinks[dayId].entry_id;
    check(confirmedId !== first && !$("recipe-link-status").textContent.includes("different recipe"),
      "The recipe loaded after the log started still needed confirming");
    today.steps[0].status = "A"; await host(today);
    await wait(() => currentStage() === "mash_start" && $("follow-state").dataset.state === "following",
      "The recipe loaded after the log started was not followed to its running rest");
    // A setting changed while it runs, as Brew Day's strike box changes a temperature, leaves it the same recipe.
    today.steps[0].props.Temp = 154; await host(today);
    await wait(async () => (await state()).recipe?.steps[0].props.Temp === 154, "The changed setting did not reach the page");
    check(currentStage() === "mash_start" && $("follow-state").dataset.state === "following" && $("confirm-recipe").hidden &&
      (await state()).recipeLinks[dayId].entry_id === confirmedId, "A changed setting stopped BrewScribe following the recipe");
    today.steps[0].status = "D"; today.steps[1].status = "A"; await host(today);
    await wait(() => currentStage() === "boil" && $("follow-state").dataset.state === "following",
      "Following did not carry on to the boil after a setting changed");
  } else if (name === "brew-again") {
    // The log from loaded-after-start, its recipe at the boil. Once it has run to the end, starting it again is another
    // brew: BrewScribe asks whether to finish the log and start a new one, and never does either by itself.
    await host(todayRun(["D", "D"]));
    await observed(async () => await ended() === 1, "The recipe running to the end wasn't recorded");
    check(!asked(), "Another brew was asked about before any step ran again");
    // Reset and started again: another brew in the same log.
    await host(todayRun(["I", "I"]));
    await host(todayRun(["A", "I"]));
    await observed(asked, "Starting the recipe again after it ran to the end didn't ask about another brew");
    check($("new-brew-text").textContent.startsWith("Today's recipe ran to the end in this log today at ") &&
      $("new-brew-text").textContent.includes(` opens "Today's recipe · `) && !$("new-brew-text").textContent.includes("saved since") &&
      !(await state()).days.some(day => day.day_id !== dayId && day.status !== "finished"),
      `Asking about another brew said the wrong thing, or started a log by itself: ${$("new-brew-text").textContent}`);
    // What's saved before answering stays in this log, and the question says so.
    input("note", "First note of the second brew");
    await save("note-form");
    await wait(() => $("new-brew-text").textContent.endsWith("The 1 entry saved since this brew began stays in this log."),
      "Asking about another brew didn't say an entry saved since stays in this log");
    $("new-brew").scrollIntoView({block: "center"});
  } else if (name === "brew-again-answered") {
    // Keep using this log: not asked again about this brew, here or after a redraw.
    const logName = (await state()).days.find(day => day.day_id === dayId).name;
    $("keep-log").click();
    await wait(async () => !asked() && !!(await state()).keptLogs[dayId], "Keep using this log didn't stop the question");
    check(document.activeElement === $("stage-title"), "The cursor wasn't put back at the stage after Keep using this log");
    await observed(async () => !asked(), "A redraw asked again about a brew the brewer kept in this log");
    const kept = (await state()).days.find(day => day.day_id === dayId);
    check(!asked() && kept.status !== "finished" && kept.name === logName, "Keep using this log changed the log");
    // That brew runs to the end in turn, and another is begun: asked again.
    await host(todayRun(["D", "D"]));
    await observed(async () => await ended() === 2, "The second run to the end wasn't recorded");
    check(!asked(), "Asked about another brew while the second was only finishing");
    await host(todayRun(["I", "I"]));
    await host(todayRun(["A", "I"]));
    await observed(asked, "A third brew in the log wasn't asked about");
    // Something typed and not saved holds the new log back: saved, it would stay in this one.
    input("ph", "5.31");
    $("start-new-log").click();
    await wait(() => !!$("new-brew-error").checkVisibility() && $("new-brew-error").textContent.startsWith("Something is typed here but not saved."),
      "Start a new log didn't say what's typed and not saved holds it back");
    check((await state()).selected === dayId && (await state()).days.find(day => day.day_id === dayId).status !== "finished",
      "Start a new log finished the log with something typed and not saved");
    input("ph", "");
    // Start a new log: this one finished, a new one open, named and following the recipe CraftBeerPi has.
    const before = dayId;
    $("start-new-log").click();
    await wait(async () => {
      const now = await state();
      return now.selected && now.selected !== before && now.days.find(day => day.day_id === before)?.status === "finished" &&
        now.recipeLinks[now.selected]?.recipe?.name === "Today's recipe" && !now.recipeLinks[now.selected].pending && await synced();
    }, "Start a new log didn't finish this log and open a new one following the recipe");
    dayId = (await state()).selected;
    confirmedId = (await state()).recipeLinks[dayId].entry_id;
    const opened = (await state()).days.find(day => day.day_id === dayId);
    check(opened.status === "active" && opened.name.startsWith("Today's recipe · ") && !asked() &&
      document.activeElement === $("stage-title") && $("log-title").textContent === opened.name,
      `The new log wasn't the one promised, or the page didn't show it: ${JSON.stringify(opened)}`);
    await wait(() => currentStage() === "mash_start" && $("follow-state").dataset.state === "following",
      "The new log didn't follow the running rest");
    const remote = await (await fetch("/api/days")).json();
    const days = remote.days || remote;
    check(days.find(day => day.day_id === before)?.status === "finished" && days.find(day => day.day_id === dayId)?.status === "active",
      "The server didn't finish the old log and open the new one");
  } else if (name === "prepare-offline") {
    finishBrewDay();
    await wait(async () => !$("start-panel").hidden && await synced(), "Recipe log did not finish normally");
    const offline = {basic: {name: "Offline confirmed recipe"}, steps: [
      {id: "heat", name: "Heat strike", type: "HeatStep", status: "I", props: {Kettle: "recipe-hlt"}},
      {id: "mash", name: "Mash rest", type: "MashStep", status: "I", props: {Kettle: "recipe-mash"}},
    ]};
    await host(offline);
    $("start-use-recipe").checked = true;
    await navigator.serviceWorker.ready;
  } else throw new Error(`Unknown private recipe case: ${name}`);
  return {passed: true, checks, dayId, confirmedId, protectedEntries};
}
