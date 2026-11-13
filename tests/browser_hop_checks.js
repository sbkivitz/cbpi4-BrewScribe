// Isolated browser_runner.py recipe only; no controller or user brew-day access.
import * as storage from "/storage.js";
import {chooseWorksheet} from "/__tests__/stages.js";
const $ = id => document.getElementById(id);
let db, checks = 0, dayId, linkId;
const recipe = {basic: {name: "Planned hop test brew"}, steps: [
  {id: "boil", name: "Boil Step", type: "BoilStep", status: "A", props: {
    Kettle: "hop-bk", Timer: 90, Hop_1: 15, Hop_1_text: "6.00 oz Willamette",
    Hop_2: 5, Hop_2_text: "3.00 oz Citra", First_Wort: "No",
    Hop_3: 15, Hop_3_text: "1 Whirlfloc Tablet",
  }},
  {id: "whirlpool", name: "Whirlpool Hop", type: "NotificationStep", status: "I", props: {
    Notification: "Cool down to 176 F. Then add 1.50 oz Calypso.",
  }},
]};
const check = (condition, message) => { checks++; if (!condition) throw new Error(message); };
const state = () => storage.localState(db);
const manual = async () => (await state()).entries.filter(entry => entry.kind === "addition");
const wait = async (condition, message) => {
  window.brewscribeTestPhase = message;
  const until = performance.now() + 20000;
  while (performance.now() < until) {
    if (await condition()) return;
    await new Promise(resolve => setTimeout(resolve, 40));
  }
  throw new Error(`${message}; ${$("error").textContent}`);
};
const input = (id, value) => {
  $(id).value = value;
  $(id).dispatchEvent(new Event("input", {bubbles: true}));
  $(id).dispatchEvent(new Event("change", {bubbles: true}));
};
const synced = async () => !(await state()).commands.length &&
  $("status").getAttribute("aria-busy") === "false" && $("status").textContent.startsWith("BrewScribe server: connected.");
const option = name => [...$("recipe-hop-choices").querySelectorAll("button")].find(button => button.textContent.includes(name));
async function host(value) {
  const response = await fetch("/__tests__/host", {method: "POST",
    headers: {"Content-Type": "application/json"}, body: JSON.stringify(value)});
  check(response.ok, "Private hop fixture update failed");
  window.dispatchEvent(new Event("online"));
  await wait(synced, "Hop fixture did not synchronize");
}
async function save() {
  const before = new Set((await manual()).map(entry => entry.entry_id));
  $("hops-form").requestSubmit();
  await wait(async () => (await manual()).some(entry => !before.has(entry.entry_id)) && await synced(), "Actual hop entry was not acknowledged");
  return (await manual()).find(entry => !before.has(entry.entry_id));
}
async function recordPlan(name) {
  const before = new Set((await manual()).map(entry => entry.entry_id));
  const button = option(name);
  button.focus();
  button.click(); button.click();
  await wait(async () => (await manual()).some(entry => !before.has(entry.entry_id)) && await synced(), `One-click ${name} was not acknowledged`);
  const fresh = (await manual()).filter(entry => !before.has(entry.entry_id));
  check(fresh.length === 1 && option(name).getAttribute("aria-disabled") === "true" &&
    option(name).textContent.startsWith("\u2713 Recorded:"),
    "One-click addition was duplicated by a rapid second click or was not marked recorded");
  check(document.activeElement === option(name), "One-click record lost the cursor instead of keeping it on its button");
  const count = (await manual()).length;
  option(name).click();
  await new Promise(resolve => setTimeout(resolve, 300));
  check((await manual()).length === count, "Pressing a ✓ Recorded button recorded the addition again");
  return fresh[0];
}
export async function runHopCase(name) {
  db ||= await storage.openDatabase("brewscribe:/");
  if (name === "recipe-plan") {
    await host({recipe, vessels: [
      {id: "hop-bk", name: "Boil Kettle"}, {id: "hop-mash", name: "Mash Tun"}, {id: "hop-hlt", name: "HLT"},
    ]});
    await wait(async () => (await state()).recipe?.steps[0]?.status === "A", "Running hop recipe was not loaded");
    $("start-form").requestSubmit();
    await wait(async () => !!option("Willamette") && !!option("Citra") && await synced(), "Expected hops are missing from the running recipe");
    dayId = (await state()).selected; linkId = (await state()).recipeLinks[dayId].entry_id;
    check(option("Willamette").textContent.includes("6.00 oz") && option("Citra").textContent.includes("3.00 oz") &&
      !$("hop-name").value && !$("hop-amount").value && !(await manual()).length, "Plan amounts were confused with timers or recorded automatically");
    const planned = await recordPlan("Willamette");
    check(planned.data.name === "Willamette" && planned.data.amount === 6 && planned.data.unit === "oz" &&
      planned.data.recipe_hop_key === "boil:Hop_1_text" && planned.data.recipe_link_id === linkId &&
      planned.data.alpha_acid_percent === undefined && !$("other-hops").open &&
      !$("hop-name").value && !$("hop-amount").value,
      "Recipe button did not directly record exactly the stated dose or required manual fields");
    $("other-hops").open = true;
    input("hop-name", "Willamette");
    input("hop-amount", "5.75 oz");
    const actual = await save();
    check(actual.data.amount === 5.75 && actual.data.name === "Willamette" &&
      actual.data.recipe_link_id === linkId && actual.data.measurement_stage === "boil" &&
      actual.data.quantity_input === "5.75 oz" && actual.data.recipe_hop_key === undefined,
      "Other could not record a changed actual amount independently of the recipe button");
    const snapshot = await (await fetch(`/api/days/${dayId}`)).json();
    check(snapshot.recipe_link.recipe.steps[0].props.Hop_1_text === "6.00 oz Willamette", "Recording an actual amount rewrote the recipe plan");
    const finingOption = () => [...$("recipe-addition-choices").querySelectorAll("button")]
      .find(button => button.textContent.includes("Whirlfloc"));
    check(!option("Whirlfloc") && !!finingOption() && finingOption().textContent.includes("1 tablet") &&
      !$("recipe-addition-plan").hidden && !$("hops-area").textContent.includes("1 Whirlfloc Tablet"),
      "Whirlfloc is still treated as a hop or loses its tablet quantity");
    $("additions-area").open = true;
    input("addition-name", "Gypsum"); input("amount", "2 g");
    const beforeFining = new Set((await manual()).map(entry => entry.entry_id));
    const plannedFining = finingOption();
    plannedFining.click(); plannedFining.click();
    await wait(async () => (await manual()).some(entry => !beforeFining.has(entry.entry_id)) && await synced(),
      "One-click Whirlfloc was not acknowledged");
    const finings = (await manual()).filter(entry => !beforeFining.has(entry.entry_id));
    check(finings.length === 1 && finings[0].data.name === "Whirlfloc" &&
      finings[0].data.amount === 1 && finings[0].data.unit === "tablet" &&
      finings[0].data.addition_type === "fining" &&
      finings[0].data.recipe_addition_key === "boil:Hop_3_text" &&
      !finings[0].data.recipe_hop_key && finingOption().getAttribute("aria-disabled") === "true" &&
      $("addition-name").value === "Gypsum" && $("amount").value === "2 g",
      "Whirlfloc became hops, duplicated a click, or overwrote an unfinished manual addition");
    input("amount", ""); input("addition-name", "");
    const shortcut = [...$("water-presets").querySelectorAll("button")].find(button => button.textContent === "Whirlfloc");
    check(!!shortcut, "Whirlfloc is not available in the boil addition shortcuts");
    shortcut.click();
    await wait(() => $("addition-name").value === "Whirlfloc" && $("addition-unit-hint").textContent.includes("tablet"),
      "Whirlfloc shortcut defaults to weight rather than tablets");
    input("amount", "1 oz");
    const beforeInvalid = (await manual()).length;
    $("addition-form").requestSubmit();
    await wait(() => $("amount").getAttribute("aria-invalid") === "true", "Whirlfloc accepted an ounce amount");
    check((await manual()).length === beforeInvalid, "Rejected Whirlfloc weight was recorded");
    input("amount", ""); input("addition-name", "Whirfloc"); input("amount", "1/2");
    $("addition-form").requestSubmit();
    await wait(async () => (await manual()).length === beforeInvalid + 1 && await synced(),
      "A manual fractional Whirfloc tablet could not be recorded");
    const half = (await manual()).find(entry => entry.data.name === "Whirfloc");
    check(half.data.amount === .5 && half.data.unit === "tablet" && half.data.addition_type === "fining" &&
      !half.data.recipe_addition_key, "Manual Whirfloc lost its tablet count or masqueraded as a recipe dose");
  } else if (name === "draft-and-whirlpool") {
    $("other-hops").open = true;
    input("hop-name", "Own blend"); input("hop-amount", "2 oz"); input("alpha-acid", "10.5");
    const citra = await recordPlan("Citra");
    check($("hop-name").value === "Own blend" && $("hop-amount").value === "2 oz" &&
      $("alpha-acid").value === "10.5" && citra.data.alpha_acid_percent === undefined &&
      citra.data.amount === 3, "Recipe recording overwrote a manual draft or borrowed its packet percentage");
    recipe.steps[0].status = "D"; recipe.steps[1].status = "A";
    await host({recipe});
    await wait(async () => (await state()).recipe.steps[1].status === "A", "Whirlpool did not become current");
    check($("composer").dataset.stage === "boil" && $("hop-name").value === "Own blend" &&
      $("hop-amount").value === "2 oz", "Recipe progress moved an unfinished hop entry");
    await save();
    await wait(() => !!option("Calypso") && $("composer").dataset.stage === "post_boil", "Whirlpool's planned addition did not follow its actual recipe instruction");
    check(option("Calypso").textContent.includes("1.50 oz") && $("recipe-hop-instruction").textContent.includes("176 F") &&
      !$("alpha-acid").value && !$("gravity-temperature").value &&
      $("phase-additions-slot").contains($("hops-area")), "Whirlpool plan lost its cooling instruction or invented readings");
    check($("vessel").value === "hop-bk", "Whirlpool notification without Kettle did not inherit the unique recipe boil kettle");
    const calypso = await recordPlan("Calypso");
    check(calypso.data.name === "Calypso" && calypso.data.amount === 1.5 && calypso.data.unit === "oz" &&
      calypso.data.vessel_id === "hop-bk" && calypso.data.measurement_stage === "post_boil" &&
      calypso.data.recipe_hop_key === "whirlpool:Notification",
      "Calypso did not save in one click with its actual recipe vessel and context");
  } else if (name === "new-definition") {
    await chooseWorksheet("boil");
    const changed = structuredClone(recipe);
    changed.steps[0].status = "A"; changed.steps[1].status = "I";
    changed.steps[0].props.Hop_1_text = "7.00 g Saaz"; changed.steps[0].props.Hop_2_text = "2.00 oz Mandarina";
    await host({recipe: changed});
    await wait(() => !$("confirm-recipe").hidden, "Changed recipe was silently adopted");
    check(!!option("Willamette") && !option("Saaz"), "Unconfirmed live recipe replaced the confirmed plan");
    $("confirm-recipe").click();
    await wait(async () => !!option("Saaz") && await synced(), "New confirmed recipe plan did not appear");
    const newLink = (await state()).recipeLinks[dayId].entry_id;
    check(newLink !== linkId, "A new recipe definition reused its old confirmation");
    const actual = await recordPlan("Saaz");
    check(actual.data.name === "Saaz" && actual.data.amount === 7 && actual.data.unit === "g" &&
      actual.data.recipe_link_id === newLink, "New plan amount or confirmation was not used for the prospective entry");
    linkId = newLink;
  } else throw new Error(`Unknown hop case: ${name}`);
  return {passed: true, checks, dayId, linkId};
}
