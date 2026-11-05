// Isolated browser_runner.py recipe only; no controller or user brew-day access.
import * as storage from "/storage.js";
import {chooseWorksheet} from "/__tests__/stages.js";
const $ = id => document.getElementById(id);
let db, checks = 0, dayId, linkId;
const recipe = {basic: {name: "Planned hop test brew"}, steps: [
  {id: "boil", name: "Boil Step", type: "BoilStep", status: "A", props: {
    Kettle: "hop-bk", Timer: 90, Hop_1: 15, Hop_1_text: "6.00 oz Willamette",
    Hop_2: 5, Hop_2_text: "3.00 oz Citra", First_Wort: "No",
  }},
  {id: "whirlpool", name: "Whirlpool Hop", type: "NotificationStep", status: "I", props: {
    Kettle: "hop-bk", Notification: "Cool down to 176 F. Then add 1.50 oz Calypso.",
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
  $("status").getAttribute("aria-busy") === "false" && $("status").textContent.startsWith("Connected.");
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
    option("Willamette").click();
    check($("hop-name").value === "Willamette" && $("hop-amount").value === "6.00 oz" &&
      !$("alpha-acid").value && !(await manual()).length, "Using a planned addition invented an actual save or packet percentage");
    input("hop-amount", "5.75 oz");
    const actual = await save();
    check(actual.data.amount === 5.75 && actual.data.name === "Willamette" &&
      actual.data.recipe_link_id === linkId && actual.data.measurement_stage === "boil" &&
      actual.data.quantity_input === "5.75 oz", "Actual amount was replaced by the planned amount");
    const snapshot = await (await fetch(`/api/days/${dayId}`)).json();
    check(snapshot.recipe_link.recipe.steps[0].props.Hop_1_text === "6.00 oz Willamette", "Recording an actual amount rewrote the recipe plan");
  } else if (name === "draft-and-whirlpool") {
    input("hop-name", "Own blend"); input("hop-amount", "2 oz"); input("alpha-acid", "10.5");
    const original = window.confirm;
    try { window.confirm = () => false; option("Citra").click(); }
    finally { window.confirm = original; }
    check($("hop-name").value === "Own blend" && $("hop-amount").value === "2 oz" &&
      $("alpha-acid").value === "10.5", "Cancelling a plan replacement changed unfinished fields");
    try { window.confirm = () => true; option("Citra").click(); }
    finally { window.confirm = original; }
    check($("hop-name").value === "Citra" && $("hop-amount").value === "3.00 oz" && !$("alpha-acid").value,
      "Explicit plan replacement retained another packet's alpha acid");
    recipe.steps[0].status = "D"; recipe.steps[1].status = "A";
    await host({recipe});
    await wait(async () => (await state()).recipe.steps[1].status === "A", "Whirlpool did not become current");
    check($("composer").dataset.stage === "boil" && $("hop-name").value === "Citra" &&
      $("hop-amount").value === "3.00 oz", "Recipe progress moved an unfinished hop entry");
    await save();
    await wait(() => !!option("Calypso") && $("composer").dataset.stage === "post_boil", "Whirlpool's planned addition did not follow its actual recipe instruction");
    check(option("Calypso").textContent.includes("1.50 oz") && $("recipe-hop-instruction").textContent.includes("176 F") &&
      !$("alpha-acid").value && !$("gravity-temperature").value &&
      $("phase-additions-slot").contains($("hops-area")), "Whirlpool plan lost its cooling instruction or invented readings");
  } else if (name === "new-definition") {
    await chooseWorksheet("boil");
    const changed = structuredClone(recipe);
    changed.steps[0].status = "A"; changed.steps[1].status = "I";
    changed.steps[0].props.Hop_1_text = "7.00 g Saaz"; changed.steps[0].props.Hop_2_text = "";
    await host({recipe: changed});
    await wait(() => !$("confirm-recipe").hidden, "Changed recipe was silently adopted");
    check(!!option("Willamette") && !option("Saaz"), "Unconfirmed live recipe replaced the confirmed plan");
    $("confirm-recipe").click();
    await wait(async () => !!option("Saaz") && await synced(), "New confirmed recipe plan did not appear");
    const newLink = (await state()).recipeLinks[dayId].entry_id;
    check(newLink !== linkId, "A new recipe definition reused its old confirmation");
    option("Saaz").click();
    const actual = await save();
    check(actual.data.name === "Saaz" && actual.data.amount === 7 && actual.data.unit === "g" &&
      actual.data.recipe_link_id === newLink, "New plan amount or confirmation was not used for the prospective entry");
    linkId = newLink;
  } else throw new Error(`Unknown hop case: ${name}`);
  return {passed: true, checks, dayId, linkId};
}
