// Only browser_runner.py's private origin: no controller or user records.
import * as storage from "/storage.js";
import {chooseWorksheet, currentStage} from "/__tests__/stages.js";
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
    // A blank name defaults to the recipe's name and the short date ("Example IPA · Nov 12"; the critique's notes).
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
    // Scott, 12 Nov 2026: a stage chosen by hand stays open until CraftBeerPi moves to its next step; then BrewScribe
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
    $("close").click();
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
    await wait(() => currentStage() === "first_runnings" && $("stage-title").textContent === "4 · First runnings" &&
      $("vessel").value === "recipe-bk", "Sparge did not automatically select first runnings and receiving boil kettle");
    check(!$("runnings-guidance").hidden && $("stage-position").textContent === "CraftBeerPi step: Sparge",
      "Recognized Sparge hides the actual runnings worksheet or stream-sampling guidance");
    input("gravity", "3.2");
    const first = (await save())[0];
    check(first.data.measurement_stage === "first_runnings" && first.data.vessel_id === "recipe-bk" &&
      !!first.data.recipe_prompt_id, "First runnings lost its actual context or used the mash source");
    $("next-stage").click();
    await wait(() => currentStage() === "last_runnings", "Last runnings cannot be selected next");
    imported.steps[2].status = "D"; imported.steps[3].status = "A";
    await host(imported);
    // Scott, 12 Nov 2026: a stage chosen by hand stays open only until CraftBeerPi's next step.
    await wait(() => currentStage() === "boil", "CraftBeerPi's next step did not end the hand-chosen last-runnings stage");
    check(JSON.stringify((await manual()).find(entry => entry.entry_id === first.entry_id).data) === JSON.stringify(first.data),
      "Recipe progress relabelled an already saved first-runnings sample");
  } else if (name === "reminder-stage-until-next-step") {
    // RECORD on a reminder and Brew Day's #stage= links both open a stage this way (Scott's choice, 11 Nov 2026).
    $("close").click();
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
    await wait(() => currentStage() === "first_runnings", "Following did not resume at CraftBeerPi's next step after the save");
    saved = await context();
    check(saved.follow_recipe === true && !Object.hasOwn(saved, "follow_after_step"), "Resumed following kept the link's pause");
    // A redraw that read storage just before a stage was chosen used to undo the choice: the 15-second refresh landed
    // there, put the page back on CraftBeerPi's step and held it (13 Nov 2026). Going offline redraws at once, so Next
    // lands in that gap every time.
    window.dispatchEvent(new Event("offline"));
    $("next-stage").click();
    await wait(async () => currentStage() === "last_runnings" && (await context()).follow_after_step === "sparge",
      "Next during a redraw didn't keep Last runnings until the step after Sparge");
    window.dispatchEvent(new Event("online"));
    await wait(synced, "BrewScribe didn't reconnect after the redraw check");
    check(currentStage() === "last_runnings" && (await context()).follow_recipe === false,
      "The next refresh took the page off the chosen Last runnings");
    $("follow-current-step").click();
    await wait(async () => currentStage() === "first_runnings" && (await context()).follow_recipe === true,
      "Follow recipe didn't go back to First runnings");
    location.hash = "#stage=pre_boil";
    await wait(async () => currentStage() === "pre_boil" && !location.hash && (await context()).follow_after_step === "sparge",
      "The before-boil link did not wait for the step after Sparge");
    $("stop-following").click();
    await wait(async () => { const now = await context(); return now.follow_recipe === false && !Object.hasOwn(now, "follow_after_step"); },
      "Pause automatic following did not keep the linked stage for good");
    linked.steps[1].status = "D"; linked.steps[2].status = "A"; await host(linked);
    check(currentStage() === "pre_boil" && $("recipe-link-status").textContent.includes("Not following the recipe"),
      "CraftBeerPi's next step overrode a pause the brewer chose");
    $("follow-current-step").click();
    await wait(() => currentStage() === "boil", "Follow did not return to the running boil");
  } else if (name === "prepare-offline") {
    $("close").click();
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
