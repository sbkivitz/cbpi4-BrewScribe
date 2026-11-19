// Fresh browser_runner.py origin only: phase controls and browser-local shortcuts.
import * as storage from "/storage.js";
import {chooseWorksheet, finishBrewDay} from "/__tests__/stages.js";
const $ = id => document.getElementById(id);
let db, checks = 0, firstDay;
const check = (condition, message) => { checks++; if (!condition) throw new Error(message); };
const state = () => storage.localState(db);
const wait = async (condition, message) => {
  window.brewscribeTestPhase = message;
  const end = performance.now() + 20000;
  while (performance.now() < end) {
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
const find = (container, name) => [...$(container).querySelectorAll("button")].find(button => button.textContent === name);
async function choose(stage) {
  await chooseWorksheet(stage);
  await wait(() => $("composer").dataset.context === `manual:${stage}`, `Could not choose ${stage}`);
}
async function start(name) {
  input("brew-name", name);
  $("start-use-recipe").checked = false;
  $("start-form").requestSubmit();
  await wait(async () => $("log-title").textContent === name && await synced(), "Private day did not start");
}
export async function runAdditionsCase(name) {
  db ||= await storage.openDatabase("brewscribe:/");
  if (name === "phase-and-favorites") {
    const response = await fetch("/__tests__/host", {method: "POST",
      headers: {"Content-Type": "application/json"}, body: JSON.stringify({vessels: [
        {id: "water-hlt", name: "HLT"}, {id: "water-mash", name: "Mash Tun"}, {id: "water-bk", name: "Boil Kettle"},
      ]})});
    check(response.ok, "Private water equipment fixture failed");
    window.dispatchEvent(new Event("online"));
    await wait(async () => (await state()).vessels?.some(vessel => vessel.id === "water-hlt") && await synced(), "Water fixture did not refresh");
    await start("Water-treatment visibility");
    firstDay = (await state()).selected;
    await choose("strike_water");
    check($("additions-area").open && $("additions-area").parentElement === $("phase-water-shortcuts") &&
      $("phase-recording").contains($("entry-form")), "Additions still follow the entire reading worksheet");
    const campden = find("water-presets", "Campden tablet");
    check(!!campden && $("phase-water-shortcuts").contains(campden) &&
      $("stage-guidance").textContent.includes("HLT"), "Campden is hidden away from the HLT preparation area");
    check($("volume-group").querySelector("legend").textContent === "Total volume" &&
      $("amount").labels[0].textContent.includes("Amount added") &&
      !find("water-presets", "Water") && !find("water-presets", "Extra water") &&
      !!find("extra-presets", "Extra water") && $("acid-strength-help").hidden,
      "Total vessel volume and optional extra water are still presented as duplicate inputs");
    find("water-presets", "Gypsum").click();
    input("amount", "2");
    const before = await state();
    const phosphoric = find("extra-presets", "Phosphoric acid");
    check(!!phosphoric, "Phosphoric fixture was not actually selected from More");
    $("more-ingredients").open = true; phosphoric.click();
    await wait(async () => (await state()).ingredientShortcuts.includes("Phosphoric acid") &&
      !!find("water-presets", "Phosphoric acid"), "More choice was not promoted and remembered");
    check(!find("extra-presets", "Phosphoric acid") && $("amount").value === "2" &&
      $("addition-name").value === "Phosphoric acid" && $("addition-quantity-preview").textContent.includes("explicit unit"),
      "Promotion duplicated the shortcut, invented a strength, or reinterpreted the existing bare quantity");
    check(!$("acid-strength-help").hidden, "Acid-specific bottle strength help did not appear on selection");
    const after = await state();
    check(JSON.stringify(after.commands) === JSON.stringify(before.commands) &&
      JSON.stringify(after.entries) === JSON.stringify(before.entries), "A shortcut preference saved an actual addition");
    input("amount", ""); input("addition-name", "");
    await choose("mash_start");
    check($("ph-group").parentElement.firstElementChild === $("ph-group") &&
      $("additions-area").open && !!find("water-presets", "Phosphoric acid") &&
      $("vessel").value === "water-mash", "Mash pH and remembered acid are not in the primary phase view");
    input("ph", "5.30"); input("amount", "2 mL");
    const active = document.activeElement;
    window.dispatchEvent(new Event("online"));
    await wait(synced, "Draft refresh did not finish");
    check($("ph").value === "5.30" && $("amount").value === "2 mL" &&
      document.activeElement === active && $("vessel").value === "water-mash",
      "Refreshing shortcuts/phase layout changed native focus, values or vessel");
    $("clear-readings").click(); input("amount", ""); input("addition-name", "");
    await choose("strike_water");
  } else if (name === "water-and-mixed-units") {
    const entries = async () => (await state()).entries.filter(entry => entry.day_id === firstDay);
    const save = async (form, data) => {
      for (const [id, value] of Object.entries(data)) input(id, value);
      const before = new Set((await entries()).map(entry => entry.entry_id));
      $(form).requestSubmit();
      await wait(async () => (await entries()).some(entry => !before.has(entry.entry_id)) && await synced(), "Mixed-unit water case did not save");
      return (await entries()).filter(entry => !before.has(entry.entry_id));
    };
    const total = (await save("entry-form", {volume: "20"}))[0];
    $("more-ingredients").open = true; find("extra-presets", "Extra water").click();
    await wait(async () => !!find("water-presets", "Extra water") && (await state()).ingredientShortcuts.includes("Water"),
      "Extra water could not be selected and remembered without renaming stored ingredients");
    check($("acid-strength-help").hidden && $("addition-context").textContent.includes("top-up"),
      "Extra water still shows irrelevant acid help or lacks its distinction from total volume");
    const extra = (await save("addition-form", {amount: "1 US gal"}))[0];
    check(extra.kind === "addition" && extra.data.name === "Water" && extra.data.amount === 1 &&
      extra.data.unit === "us_gal" && (await entries()).filter(entry => entry.kind === "volume").length === 1 &&
      JSON.stringify((await entries()).find(entry => entry.entry_id === total.entry_id).data) === JSON.stringify(total.data),
      "An added-water entry changed, derived or duplicated the measured total volume");
    const expected = [["Gypsum", "3", "g"], ["Epsom salt", "1 oz", "oz"], ["Calcium chloride", "2", "g"]];
    for (const [name, amount, unit] of expected) {
      $("more-ingredients").open = true;
      (find("water-presets", name) || find("extra-presets", name)).click();
      await wait(() => $("addition-name").value === name, `Could not choose ${name}`);
      const entry = (await save("addition-form", {amount}))[0];
      check(entry.data.name === name && entry.data.unit === unit &&
        entry.data.amount === Number.parseFloat(amount), "An explicit ounce entry changed later gram defaults or converted the original amount");
    }
    input("addition-name", ""); input("amount", "");
    await choose("strike_water");
  } else if (name === "next-day") {
    const recorded = (await state()).entries.filter(entry => entry.day_id === firstDay && entry.kind === "addition");
    const campden = recorded.filter(entry => entry.data.name === "Campden tablet");
    check(campden.length === 1 && campden[0].data.amount === .5 && campden[0].data.unit === "tablet" &&
      campden[0].data.vessel_id === "water-hlt" && campden[0].data.measurement_stage === "strike_water",
      "Native Campden recording lost its actual quantity, unit, vessel or phase");
    finishBrewDay();
    await wait(async () => !$("start-panel").hidden && await synced(), "Private water day did not finish");
    await start("Next water-treatment day");
    await choose("strike_water");
    check((await state()).selected !== firstDay && !!find("water-presets", "Phosphoric acid") &&
      !find("extra-presets", "Phosphoric acid") && !$("amount").value && !$("addition-name").value,
      "Next brew day lost its preferred shortcut or inherited a quantity/product strength");
  } else if (name === "reset") {
    input("amount", "2 mL");
    $("more-ingredients").open = true;
    $("reset-ingredient-shortcuts").click();
    await wait(async () => !(await state()).ingredientShortcuts.length && !!find("extra-presets", "Phosphoric acid"),
      "Remembered shortcuts could not be reset");
    check($("amount").value === "2 mL" && !!find("water-presets", "Campden tablet"),
      "Reset changed an unsaved quantity or removed strike-water Campden");
    input("amount", "");
  } else throw new Error(`Unknown additions case: ${name}`);
  return {passed: true, checks, firstDay, dayId: (await state()).selected};
}
