// Fresh private browser_runner.py origin only. Exercises real DOM, API and IndexedDB.
import * as storage from "/storage.js";
import {chooseWorksheet, currentStage} from "/__tests__/stages.js";
const $ = id => document.getElementById(id);
let assertionCount = 0;
const check = (condition, message) => { assertionCount++; if (!condition) throw new Error(message); };
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const wait = async (condition, message) => {
  window.brewscribeTestPhase = message;
  const until = performance.now() + 20000;
  while (performance.now() < until) { if (await condition()) return; await sleep(40); }
  throw new Error(`${message}; global error: ${$("error").textContent}; local errors: ${[...document.querySelectorAll(".field-error:not([hidden])")].map(n => n.textContent).join("; ")}`);
};
const input = (id, value) => {
  $(id).value = value;
  $(id).dispatchEvent(new Event("input", {bubbles: true}));
  $(id).dispatchEvent(new Event("change", {bubbles: true}));
};
const refresh = () => window.dispatchEvent(new Event("online"));
let result = $("result");
if (!result) { result = document.createElement("p"); result.id = "result"; document.body.append(result); }
let db, originalFetch;
const host = async body => {
  const response = await fetch("/__tests__/host", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  check(response.ok, "Private host fixture failed");
};
const vessels = [{id: "test-bk", name: "Boil Kettle"}, {id: "test-mash", name: "Mash Tun"}, {id: "test-hlt", name: "HLT"}];
const recipe = {
  basic: {name: "Private recipe", brewing_reference: {
    mash_water: {value: 20, unit: "l"}, grist: {value: 5, unit: "kg"},
    ions_ppm: {chloride: 150, sulfate: 75, calcium: 0}, mash_ph_target: 5.4,
  }},
  steps: [
    {id: "heat", name: "Heat strike", type: "HeatStep", status: "I", props: {Kettle: "test-hlt"}},
    {id: "mash", name: "Mash", type: "MashStep", status: "I", props: {Kettle: "test-mash"}},
    {id: "boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "test-bk"}},
  ],
};
const manualKinds = ["volume", "gravity", "ph", "addition", "note"];
const forms = {readings: "entry-form", addition: "addition-form", hops: "hops-form", note: "note-form"};
const fields = {readings: "volume", addition: "amount", hops: "hop-amount", note: "note"};
const statuses = {readings: "save-status", addition: "addition-save-status", hops: "hops-save-status", note: "note-save-status"};
try {
  await import("/__tests__/checks.js");
  check(result.dataset.passed === "true", "Storage checks failed");
  result.dataset.passed = "running";
  db = await storage.openDatabase("brewscribe:/");
  const state = () => storage.localState(db);
  const manual = async () => (await state()).entries.filter(e => manualKinds.includes(e.kind));
  const synced = async () => !(await state()).commands.length && $("status").textContent.startsWith("BrewScribe server: connected.");
  await wait(synced, "Initial connection failed");
  check(!(await state()).days.length, "UI suite needs a fresh private origin");
  check($("recording-fields").disabled && !$("kind") && !document.querySelector('[name="entry-kind"],[role="tablist"],form form'),
    "Initial capture state or fixed-purpose forms are incorrect");
  check(!$("water-form") && document.querySelectorAll("#addition-form").length === 1 &&
    $("additions-area").querySelector("summary").textContent === "Treatments & additions",
    "Water and Other still offer two conflicting routes");
  for (const control of document.querySelectorAll("input,select,textarea")) check(control.labels?.length || control.getAttribute("aria-label"), `Unlabelled ${control.id}`);
  check(["start", "close", "show-brew-days", "brews", "download"].every(id => !$(id).closest("details")) && $("sync").hidden,
    "Lifecycle actions are buried or routine sync is exposed");
  check(!$("start-panel").hidden && $("selected-log").hidden && $("brew-workspace").hidden &&
    $("log-history").hidden && !$("show-brew-days").hidden,
    "A fresh page is headed by a previous brew log instead of the primary new-day action");
  check($("recipe-work").closest("#recipe-details") && !$("recipe-details").open &&
    !$("entry-form").contains($("recipe-details")) &&
    $("recipe-work").compareDocumentPosition($("entry-form")) & Node.DOCUMENT_POSITION_PRECEDING,
    "Recipe history is still ahead of the actual recording work");
  check($("acid-strength-help").textContent.includes("strength unknown") && $("acid-strength-help").hidden,
    "Irrelevant acid instructions are shown before an acid is selected");
  check(!document.querySelector('select[id$="temperature-unit"],select#calibration-unit') &&
    !$("preferred-temperature-unit"), "Temperature units still ask for a second preference");
  check($("volume").labels[0].contains($("volume-number-unit")) &&
    $("volume-number-unit").textContent.includes("US") &&
    $("gravity").labels[0].contains($("gravity-number-unit")) &&
    $("gravity-number-unit").textContent.includes("Bx"),
    "Primary reading labels do not show their active units");
  check($("volume-group").contains($("volume-unit")) && $("gravity-group").contains($("instrument")) &&
    $("gravity-group").contains($("scale")) && $("gravity-format-summary"),
    "Format controls are detached from their readings");
  for (const [unit, number] of [
    ["gravity-temperature-unit", "gravity-temperature"], ["ph-temperature-unit", "ph-temperature"]]) {
    check(!!($(unit).compareDocumentPosition($(number)) & Node.DOCUMENT_POSITION_FOLLOWING),
      `${unit} must precede ${number} in reading and keyboard order`);
  }
  check($("water-reference").textContent.includes("150 ppm chloride / 75 ppm sulfate") &&
    $("water-reference").textContent.includes("ratio alone is insufficient") &&
    $("water-reference").querySelector('a[href="https://www.brunwater.com/water-knowledge"]'),
    "Illustrative water reference omitted direction, concentration, qualification or citation");
  await host({vessels, recipe});
  refresh();
  await wait(async () => $("vessel").options.length === 4 && $("recipe-status").textContent.includes("Private recipe") && await synced(), "Vessels and recipe did not finish refreshing");
  input("brew-name", "Private round two");
  $("start-use-recipe").checked = false;
  $("start-form").requestSubmit();
  await wait(async () => !$("close").disabled && await synced(), "Start failed");
  const dayId = (await state()).selected;
  check(document.activeElement === $("log-title"), "Start lost keyboard orientation");
  check($("start-panel").hidden && !$("selected-log").hidden && !$("brew-workspace").hidden &&
    $("log-eyebrow").textContent === "CURRENT BREW DAY",
    "An active brew day still competes with a new-day form or looks like history");
  for (const id of ["volume", "gravity", "ph", "gravity-temperature", "ph-temperature", "alpha-acid"]) {
    const range = $(`${id}-range`), controls = range.closest(".reading-adjustment").querySelectorAll("button,input");
    check([...controls].every(n => !n.disabled) && $(id).value === "", `${id} cannot be adjusted directly from blank`);
    controls[0].click(); controls[2].click();
    check($(id).value !== "" && Number.isFinite(Number($(id).value)), `${id} direct fine adjustment needs typed input`);
    range.dispatchEvent(new Event("input", {bubbles: true}));
    check($(id).value === range.value && !(await manual()).length, `${id} adjustment did not enter the value or autosaved it`);
    input(id, "");
  }
  input("gravity", "1.052");
  check(!$("gravity-confirm-sample").hidden && $("gravity-adjustment-help").textContent.includes("Specific Gravity"),
    "SG-shaped Brix has no exact scale confirmation");
  check($("use-gravity").disabled, "Unconfirmed scale slip is usable as dilution advice");
  $("gravity-confirm-sample").click();
  check($("gravity-confirm-sample").hidden && $("gravity").value === "1.052",
    "Scale confirmation changed actual reading");
  $("clear-readings").click();
  const choose = async stage => {
    await chooseWorksheet(stage);
    await wait(() => currentStage() === (stage || "") &&
      ($("composer").dataset.context === (stage ? `manual:${stage}` : "general") ||
        (stage && $("composer").dataset.context.startsWith("recipe:") && $("composer").dataset.context.endsWith(`:${stage}`))), `Choose ${stage}`);
  };
  const chooseVessel = async id => {
    input("vessel", id);
    await wait(async () => (await state()).vesselChoices[storage.vesselChoiceKey(dayId, $("composer").dataset.context)] === id, "Vessel choice was not remembered");
  };
  const navigate = async (direction, stage) => {
    $(`${direction}-stage`).click();
    await wait(() => currentStage() === stage, `${direction} did not reach ${stage}`);
  };
  const preset = async name => {
    $("additions-area").open = true;
    const button = [...document.querySelectorAll(".ingredient-presets button")].find(b => b.textContent === (name === "Water" ? "Extra water" : name));
    check(button, `Missing ${name} shortcut`);
    if (button.closest("#more-ingredients")) $("more-ingredients").open = true;
    button.click();
    await wait(() => $("addition-name").value === name, `Could not select ${name}`);
    await sleep(50);
  };
  const save = async (kind, values) => {
    if (["addition", "hops"].includes(kind)) $({addition: "additions-area", hops: "hops-area"}[kind]).open = true;
    for (const [id, value] of Object.entries(values)) input(id, value);
    const before = (await manual()).map(e => e.entry_id);
    $(forms[kind]).requestSubmit();
    await wait(async () => await synced() && (await manual()).some(e => !before.includes(e.entry_id)) &&
      $(`${statuses[kind]}-brief`).textContent.includes("on the server"), `Save ${kind}`);
    const added = (await manual()).filter(e => !before.includes(e.entry_id));
    const brief = $(`${statuses[kind]}-brief`).textContent;
    check(brief.includes($("stage-title").textContent.replace(/^\d+ · /, "")) &&
      (!added[0].data.vessel || brief.includes(` in ${added[0].data.vessel}`)),
      `${kind} receipt does not identify its actual stage and vessel (or vessel-free note)`);
    check(brief.startsWith("\u2713 Saved") && brief.includes("on the server") &&
      !brief.includes("sends when connected") && !$(fields[kind]).value, `${kind} has no accurate nearby server receipt`);
    return added;
  };
  const reject = async (kind, field, pattern) => {
    const before = (await manual()).length, queue = (await state()).commands.length;
    $(forms[kind]).requestSubmit();
    await wait(() => $(field).getAttribute("aria-invalid") === "true" &&
      [...document.querySelectorAll(".field-error:not([hidden])")].some(n => pattern.test(n.textContent)), `No local rejection for ${field}`);
    check(document.activeElement === $(field) && $("error").hidden &&
      (await manual()).length === before && (await state()).commands.length === queue,
      `${field} rejection lost focus, leaked a partial save or used top-only feedback`);
    check(!$("context-status").textContent, "A failed save retained selection-shaped success feedback");
  };
  await choose("strike_water");
  await wait(() => $("vessel").value === "test-hlt" && $("additions-area").open, "Strike water did not open additions or resolve HLT");
  check($("gravity-temperature-unit").value === "f" && $("ph-temperature-unit").value === "f", "Fresh samples do not default to explicit browser F preference");
  check(!$("context") && document.querySelectorAll(".stage-actions").length === 1,
    "A duplicate stage selector still competes with the arrows");
  input("amount", "2.5");
  $("addition-name").focus();
  $("addition-name").value = " Lactic acid (88%)";
  $("addition-name").dispatchEvent(new Event("input", {bubbles: true}));
  check($("addition-name").value === " Lactic acid (88%)" &&
    $("addition-unit-hint").textContent.includes("mL") &&
    $("addition-quantity-preview").textContent.includes("explicit unit"),
    "Typing a name before blur reinterprets an existing bare quantity or rewrites spaces");
  await reject("addition", "amount", /explicit unit/);
  input("amount", ""); input("addition-name", ""); input("amount", "3");
  $("addition-name").value = "Phosphoric acid";
  await reject("addition", "amount", /explicit unit/);
  check($("addition-unit-hint").textContent.includes("mL"), "Submit skipped current ingredient default reconciliation");
  input("amount", ""); input("addition-name", "");
  await preset("Gypsum");
  check(!$("draft-state").textContent.includes("Unsaved draft"), "Ingredient-only preset caused a noisy unsaved-Finish warning");
  check($("amount").value === "" && $("addition-unit-hint").textContent.includes("g by default"), "Gypsum invents a dose or uses mL");
  input("amount", "3");
  await preset("Lactic acid");
  await preset("Gypsum");
  check($("addition-quantity-preview").textContent.includes("Will record: 3 g"),
    "Returning to the original default retained a stale guard or changed its unit");
  await preset("Lactic acid");
  await preset("Water");
  check($("addition-quantity-preview").textContent.includes("for example 3 g"),
    "Repeated ingredient changes forgot the quantity's original unit");
  await choose("mash_start"); await choose("strike_water");
  check($("addition-quantity-preview").textContent.includes("for example 3 g"),
    "Returning to a draft lost the quantity's original unit");
  input("amount", "");
  await preset("Lactic acid"); input("amount", "2.");
  await preset("Gypsum");
  check($("addition-quantity-preview").textContent.includes("unfinished quantity") &&
    !$("addition-quantity-preview").textContent.includes("2. mL"),
    "Unfinished decimal was treated as a measured number");
  input("amount", ""); await preset("Gypsum");
  const salt = (await save("addition", {amount: "1/2"}))[0];
  check(salt.data.amount === .5 && salt.data.unit === "g" && salt.data.quantity_input === "1/2" &&
    salt.data.vessel_id === "test-hlt" && salt.data.measurement_stage === "strike_water", "Salt amount, original input or context changed");
  await preset("Gypsum");
  input("amount", "1/");
  await preset("Lactic acid");
  check($("amount").value === "1/" && $("addition-name").value === "Lactic acid" &&
    $("addition-quantity-preview").textContent.includes("Ingredient changed"), "A partial quantity blocked the requested ingredient or lost its explanation/raw text");
  check($("addition-quantity-preview").textContent.split("Enter a positive quantity").length === 2,
    "An incomplete quantity repeats its correction instruction");
  input("amount", "2");
  check($("addition-quantity-preview").textContent.includes("“2”") &&
    !$("addition-quantity-preview").textContent.includes("“1/”") &&
    !$("addition-quantity-preview").textContent.includes("unfinished quantity"),
    "Replacing an unfinished fraction retained its old text or unfinished-number explanation");
  await reject("addition", "amount", /explicit unit|explicit valid unit/);
  check($("addition-quantity-preview").hidden, "Rejected quantity repeats the same explanation in its preview");
  input("amount", "2 mL");
  check(!$("amount").hasAttribute("aria-invalid") && $("amount-error").hidden,
    "Correcting a water quantity retained a stale invalid marking");
  const acid = (await save("addition", {"addition-name": "Lactic acid (88%)", amount: "2 mL"}))[0];
  check(acid.data.unit === "mL" && acid.data.amount === 2 && acid.data.quantity_input === "2 mL" &&
    !("alpha_acid_percent" in acid.data), "Acid save changed actuals or inherited hops metadata");
  await preset("Gypsum"); input("amount", "2.5 mL"); input("amount", "2.5");
  await reject("addition", "amount", /explicit mL unit was removed/);
  check(!$("addition-quantity-preview").textContent.includes("Will record"), "Deleted mL was reinterpreted as grams");
  await choose("mash_start"); await choose("strike_water");
  await reject("addition", "amount", /explicit mL unit was removed/);
  input("amount", "2.5 g");
  check($("addition-quantity-preview").textContent.includes("Will record: 2.5 g"),
    "An explicit replacement unit cannot resolve a deleted-unit warning");
  input("amount", ""); input("amount", "2.5");
  check($("addition-quantity-preview").textContent.includes("Will record: 2.5 g"),
    "Clearing the quantity did not deliberately release its removed-unit guard");
  input("amount", "");
  await preset("Gypsum"); input("amount", "3");
  await preset("Phosphoric acid");
  check($("amount").value === "3", "Ingredient change rewrote original bare input");
  await reject("addition", "amount", /explicit unit/);
  input("amount", ""); input("amount", "2.5");
  check($("addition-quantity-preview").textContent.includes("2.5 mL"), "Clearing quantity did not release default guard");
  await save("addition", {amount: "2.5", "addition-name": "Phosphoric acid, strength unknown"});
  for (const [raw, name] of [["3 gg", "Gypsum"], ["2 mml", "Lactic acid"]]) {
    await preset(name); input("amount", raw);
    await reject("addition", "amount", /typo/);
    check($("custom-unit-label").hidden, "Likely typo received an unconditional custom-unit bypass");
    check($("addition-quantity-preview").hidden, "Typo rejection repeats its preview message");
  }
  input("addition-name", "Custom nutrient"); input("amount", "2 scoops");
  await reject("addition", "amount", /custom unit/);
  check(!$("custom-unit-label").hidden, "No deliberate path for a legitimate custom unit");
  $("custom-unit").checked = true; $("custom-unit").dispatchEvent(new Event("change", {bubbles: true}));
  check(!$("custom-unit-label").hidden && $("custom-unit").checked, "Confirmed custom-unit checkbox vanished");
  check(!$("amount").hasAttribute("aria-invalid") && $("amount-error").hidden &&
    $("addition-quantity-preview").textContent.includes("Will record: 2 scoops"),
    "Explicit custom-unit confirmation retains a stale rejection beside its valid preview");
  input("amount", "2");
  await reject("addition", "amount", /explicit scoops unit was removed/);
  input("amount", "2 scoops"); $("custom-unit").checked = true;
  $("custom-unit").dispatchEvent(new Event("change", {bubbles: true}));
  const custom = (await save("addition", {}))[0];
  check(custom.data.amount === 2 && custom.data.unit === "scoops" && custom.data.quantity_input === "2 scoops",
    "Confirmed custom unit was converted or lost original input");
  await choose("mash_start");
  check($("reading-destination").textContent === "To: Early mash · Mash Tun" &&
    $("save").getAttribute("aria-describedby") === "reading-destination" &&
    $("addition-destination").textContent === "To: Early mash · Mash Tun" &&
    $("note-destination").textContent === "To: Early mash · note (no vessel)",
    "Contextual Save rows hide the destination or imply a vessel on a note");
  check($("additions-area").open && $("vessel").value === "test-mash", "Mash additions did not use Mash Tun");
  await preset("Gypsum");
  check($("addition-unit-hint").textContent.includes("g by default"), "Mash changed Gypsum to mL");
  input("amount", ""); input("addition-name", "");
  {
    // Save with every box empty: one message for the form, no box marked, the cursor in the stage's first reading.
    const before = (await manual()).length, queue = (await state()).commands.length;
    $("entry-form").requestSubmit();
    await wait(() => $("entry-form-error") && !$("entry-form-error").hidden &&
      $("entry-form-error").textContent.includes("Enter a volume, gravity or pH reading first"), "Empty Save gave no message");
    const first = $("volume-group").parentElement.firstElementChild.id.replace(/-group$/, "");
    check(!$("entry-form").querySelector('[aria-invalid="true"]') && document.activeElement === $(first) &&
      (await manual()).length === before && (await state()).commands.length === queue,
      "Empty Save marked a box, lost the cursor or saved something");
  }
  input("volume", "7.5");
  input("volume-unit", "l");
  await reject("readings", "volume", /unit or scale changed/);
  check($("volume").value === "7.5" && !$("volume-confirm-unit").hidden, "Volume unit change converted/cleared number or lacks explicit confirmation");
  $("volume-confirm-unit").click();
  const confirmed = (await save("readings", {}))[0];
  check(confirmed.data.value === 7.5 && confirmed.data.unit === "l", "Explicit interpretation was not saved exactly");
  check($("save-status-brief").textContent.includes("7.5 L"), "Immediate receipt omits the saved amount or unit");
  input("volume", "30");
  input("volume-unit", "us_gal");
  check(!$("volume-confirm-unit").hidden, "A new volume unit bypassed the measured-meaning check");
  await choose("mash_end");
  await choose("mash_start");
  check($("volume").value === "30" && !$("volume-confirm-unit").hidden, "Returning draft lost its original unit guard");
  $("volume-range").closest(".reading-adjustment").querySelector("button").click();
  check(!$("volume-confirm-unit").hidden, "Fine adjustment accepted a changed unit");
  input("volume-unit", "l");
  check($("volume-confirm-unit").hidden, "Returning to the entered volume unit still requires reinterpretation");
  const returnedVolume = (await save("readings", {}))[0];
  check(returnedVolume.data.unit === "l" && returnedVolume.data.value === 29.99,
    "Unit round trip or adjustment converted the original number");
  const beforeClear = (await manual()).length, setupBeforeClear = JSON.stringify((await state()).instrumentSetup);
  input("note", "Clear must keep this separate draft");
  input("ph", "57");
  await reject("readings", "ph", /between 0 and 14/);
  $("clear-readings").click();
  check(!$("ph").hasAttribute("aria-invalid") && $("ph-error").hidden &&
    ["volume", "gravity", "ph", "gravity-temperature", "ph-temperature"].every(id => !$(id).value) &&
    $("note").value === "Clear must keep this separate draft" && (await manual()).length === beforeClear &&
    JSON.stringify((await state()).instrumentSetup) === setupBeforeClear,
    "Clear retained a reading error or removed saved entries, another draft or instrument setup");
  // Undo clear takes Clear's place for 10 seconds and puts the readings back; typing again brings Clear back.
  check(!$("undo-clear").hidden && $("clear-readings").hidden, "Undo clear did not take Clear's place");
  $("undo-clear").click();
  check($("ph").value === "57" && $("undo-clear").hidden && !$("clear-readings").hidden &&
    (await manual()).length === beforeClear, "Undo clear did not put the reading back, or saved it");
  $("clear-readings").click();
  input("volume", "3");
  check($("undo-clear").hidden && !$("clear-readings").hidden, "Typing after a clear left Undo clear in Clear's place");
  $("clear-readings").click();
  input("note", "");
  const beforeMultiError = (await manual()).map(entry => entry.entry_id), contextBeforeJump = $("composer").dataset.context;
  for (const id of ["volume", "gravity", "ph"]) {
    $(`jump-${id}`).click();
    check(document.activeElement === $(id) && $("composer").dataset.context === contextBeforeJump &&
      JSON.stringify((await manual()).map(entry => entry.entry_id)) === JSON.stringify(beforeMultiError),
      `${id} shortcut changed context/records or failed to focus its fixed field`);
  }
  input("instrument", "hydrometer"); input("gravity", "1050"); input("ph", "15"); input("ph-temperature", "21");
  await reject("readings", "gravity", /SG from/);
  check($("gravity").getAttribute("aria-invalid") === "true" && $("ph").getAttribute("aria-invalid") === "true" &&
    !$("gravity-error").hidden && !$("ph-error").hidden && !$("reading-errors").hidden &&
    $("reading-errors").textContent.includes("2 readings") &&
    $("reading-errors").querySelectorAll('a[href="#gravity"],a[href="#ph"]').length === 2 &&
    $("gravity-error").textContent.includes("Reading 1 of 2 to correct") &&
    $("ph-error").textContent.includes("Reading 2 of 2 to correct") &&
    JSON.stringify((await manual()).map(entry => entry.entry_id)) === JSON.stringify(beforeMultiError),
    "Save did not identify both invalid readings before an atomic rejection");
  $("reading-errors").querySelector('a[href="#ph"]').click();
  check(document.activeElement === $("ph") && $("ph").value === "15" && $("gravity").value === "1050",
    "Error summary link lost focus or an unsaved value");
  input("scale", "brix");
  check($("reading-errors").hidden && !$("reading-errors").textContent,
    "Changing an invalid reading's scale retained an outdated error list");
  $("clear-readings").click();
  input("instrument", "refractometer"); input("scale", "brix"); input("gravity", "12.5");
  input("scale", "sg"); input("scale", "brix");
  check($("gravity-confirm-unit").hidden && $("gravity").value === "12.5", "Gravity scale round trip retained a stale meaning guard");
  input("ph-temperature-unit", "c"); input("ph-temperature", "21");
  input("ph-temperature-unit", "f"); input("ph-temperature-unit", "c");
  check($("ph-temperature-confirm-unit").hidden && $("ph-temperature").value === "21",
    "Sample temperature round trip retained a stale meaning guard");
  $("clear-readings").click();
  input("ph-temperature-unit", "f");
  check($("reading-errors").hidden && !$("reading-errors").textContent, "Clear retained the aggregate error summary");
  input("instrument", "refractometer");
  input("gravity", "12"); input("scale", "sg");
  // Empty boxes stay empty: no example number that could pass for a reading.
  check(!$("gravity").placeholder && $("gravity-number-unit").textContent.includes("SG") &&
    !$("gravity-number-unit").textContent.includes("Bx"),
    "Gravity's label contradicts its selected scale, or an example number sits in the empty box");
  await reject("readings", "gravity", /unit or scale changed/);
  check($("gravity-confirm-unit").hidden && $("gravity-error").textContent.includes("0.9 to 1.5") &&
    $("gravity-error").textContent.includes("Switch back") && !$("gravity-error").textContent.includes("Confirm its new meaning below"),
    "Out-of-range scale guard directs the brewer to a hidden confirmation");
  input("gravity", "1.050");
  input("gravity-temperature", "68"); input("gravity-temperature-unit", "c");
  await reject("readings", "gravity-temperature", /unit or scale changed/);
  input("gravity-temperature", "20");
  input("ph", "57");
  await reject("readings", "ph", /between 0 and 14/);
  check($("gravity").value === "1.050", "Invalid sibling discarded a good draft");
  input("ph", "5.35"); input("ph-temperature", "70"); input("ph-temperature-unit", "c");
  await reject("readings", "ph-temperature", /unit or scale changed/);
  $("ph-temperature-confirm-unit").click();
  await reject("readings", "ph-temperature", /usual cooled-sample range/);
  check(!$("ph-temperature-confirm-sample").hidden && $("gravity").value === "1.050",
    "Unusual temperature has no exact confirmation or leaked/discarded its valid sibling");
  $("ph-temperature-confirm-sample").click();
  const bundle = await save("readings", {});
  check(bundle.length === 2 && bundle.find(e => e.kind === "gravity").data.temperature === 20 &&
    bundle.find(e => e.kind === "ph").data.temperature === 70, "Atomic sibling save changed confirmed temperatures or invented blank volume");
  // Readings saved together share one time in "Saved here" rather than repeating it after each value.
  const savedHere = $("stage-records").textContent;
  check(savedHere.includes("1.05 SG (20 °C) · pH 5.35 (70 °C), ") || savedHere.includes("pH 5.35 (70 °C) · 1.05 SG (20 °C), "),
    `Readings saved together don't share one time in Saved here: ${savedHere}`);
  const gravityRow = $("entries").querySelector(`[data-entry-id="${bundle.find(e => e.kind === "gravity").entry_id}"] .entry-data`);
  check(gravityRow.textContent.includes("sample 20 C"), "History hides gravity sample temperature");
  input("instrument", "refractometer"); input("gravity", "1.054");
  await reject("readings", "gravity", /Brix is selected/);
  input("instrument", "hydrometer");
  check($("gravity-error").hidden && !$("gravity").hasAttribute("aria-invalid") &&
    !$("gravity-confirm-unit").hidden && $("gravity").value === "1.054",
    "Scale correction retained stale Brix error or bypassed actual-unit confirmation");
  $("clear-readings").click();
  input("ph", "5.42"); input("ph-temperature-unit", "f"); input("ph-temperature", "22");
  await reject("readings", "ph-temperature", /22 F/);
  input("ph-temperature-unit", "c");
  check($("ph-temperature-error").hidden && !$("ph-temperature").hasAttribute("aria-invalid") &&
    !$("ph-temperature-confirm-unit").hidden && $("ph-temperature").value === "22",
    "Temperature correction retained stale F error or bypassed actual-unit confirmation");
  check($("draft-state").textContent.includes("Reloading or closing it loses them"),
    "Draft notice implies persistence across reloads");
  $("clear-readings").click();
  // Typed samples keep their unit and warning; blank samples follow the host.
  input("ph", "5.4"); input("ph-temperature-unit", "c"); input("ph-temperature", "21"); input("ph-temperature-unit", "f");
  await choose("mash_end");
  check($("ph-temperature-unit").value === "f" && $("gravity-temperature-unit").value === "f" &&
    !$("gravity").value && !$("ph").value, "A fresh stage inherited an ad-hoc C setting or sample");
  await choose("mash_start");
  check($("ph-temperature").value === "21" && $("ph-temperature-unit").value === "f" &&
    !$("ph-temperature-confirm-unit").hidden && $("gravity-temperature-unit").value === "f",
    "Stage draft lost its typed unit warning or its blank independent sample ignored the saved preference");
  $("clear-readings").click();
  input("ph-temperature-unit", "f"); input("ph-temperature", "72");
  await host({temperature_unit: "c"});
  refresh();
  await wait(async () => (await state()).hostTemperatureUnit === "c" &&
    $("gravity-temperature-unit").value === "c" && await synced(), "CraftBeerPi's Celsius setting was not followed");
  $("open-instrument-settings").click();
  input("wort-factor", "1.04"); input("refractometer-atc", "yes");
  input("calibration-temperature", "20");
  check($("calibration-unit").value === "c", "Calibration setup did not follow CraftBeerPi");
  $("instrument-form").requestSubmit();
  await wait(() => !$("instrument-dialog").open, "Setup save failed");
  check($("ph-temperature").value === "72" && $("ph-temperature-unit").value === "f" &&
    $("gravity-temperature-unit").value === "c",
    "Preference changed a typed sample's meaning or left its blank independent sample stale");
  $("clear-readings").click();
  check($("ph-temperature-unit").value === "c" && $("gravity-temperature-unit").value === "c",
    "Clear retained a stale empty sample unit instead of the saved preference");
  await choose("pre_boil");
  check($("ph-temperature-unit").value === "c" && $("gravity-temperature-unit").value === "c", "Saved C preference not used for fresh stage");
  await choose("mash_end");
  check($("ph-temperature-unit").value === "c", "An empty returning stage retained a stale temperature preference");
  await choose("pre_boil");
  input("scale", "brix"); input("instrument", "refractometer");
  input("scale", "sg"); input("gravity", "13.5"); input("scale", "brix");
  $("atc-range").checked = true; $("atc-range").dispatchEvent(new Event("change", {bubbles: true}));
  check($("use-gravity").disabled && !$("gravity-confirm-unit").hidden, "Changed scale has no preview guard");
  $("gravity-confirm-unit").click();
  check(!$("use-gravity").disabled && $("gravity-conversion").textContent.includes("SG") &&
    !$("gravity-conversion").textContent.includes("Check and confirm") && $("gravity").value === "13.5",
    "Scale confirmation leaves SG advice stale or changes the actual reading");
  $("atc-range").checked = false; $("atc-range").dispatchEvent(new Event("change", {bubbles: true}));
  input("gravity-temperature-unit", "f"); input("gravity-temperature", "20"); input("gravity-temperature-unit", "c");
  check($("use-gravity").disabled && !$("gravity-temperature-confirm-unit").hidden, "Changed temperature has no preview guard");
  $("gravity-temperature-confirm-unit").click();
  check(!$("use-gravity").disabled && !$("gravity-conversion").textContent.includes("Check and confirm") &&
    $("gravity-temperature").value === "20", "Temperature-unit confirmation leaves SG advice stale or converts the sample");
  $("clear-readings").click();
  const beforeAdvice = (await manual()).length;
  input("gravity", "12"); $("atc-range").checked = true; $("atc-range").dispatchEvent(new Event("change", {bubbles: true}));
  await wait(() => !$("use-gravity").disabled, "Corrected SG advice unavailable");
  $("use-gravity").click();
  await wait(() => $("dilution-sg").value === "1.046", "Dilution SG is not rounded to three displayed decimals");
  check(Number($("dilution-sg").dataset.originalValue) > 1.0464, "Full-precision SG was discarded");
  input("dilution-volume", "5"); input("target-sg", "1.04");
  $("dilution-form").requestSubmit();
  await wait(() => $("dilution-result").textContent.includes("Suggested water"), "Dilution advice failed");
  check((await manual()).length === beforeAdvice, "Advice created an actual entry");
  for (const [values, field, pattern] of [
    [{"dilution-volume": "0"}, "dilution-volume", /greater than zero/],
    [{"dilution-volume": "20", "dilution-sg": "1"}, "dilution-sg", /above 1.000/],
    [{"dilution-sg": "1.045", "target-sg": "1"}, "target-sg", /above 1.000/],
    [{"target-sg": "1.055"}, "target-sg", /Water can only lower SG/],
    [{"target-sg": ""}, "target-sg", /valid Target SG/],
  ]) {
    for (const [id, value] of Object.entries(values)) input(id, value);
    check(!$("dilution-result").textContent, "Edited calculator kept stale successful advice");
    $("dilution-form").requestSubmit();
    await wait(() => $(field).getAttribute("aria-invalid") === "true", `Missing calculator error on ${field}`);
    check(document.activeElement === $(field) && $(`${field}-error`).getAttribute("role") === "alert" &&
      pattern.test($(`${field}-error`).textContent) && $(`${field}-error`).textContent.startsWith("Not calculated:") &&
      $(field).getAttribute("aria-describedby").includes(`${field}-error`) && $("error").hidden &&
      !$("dilution-result").textContent, "Calculator failure is top-only, stale, unassociated or unfocused");
  }
  input("target-sg", "1.04");
  $("dilution-form").requestSubmit();
  await wait(() => $("dilution-result").textContent.includes("Suggested water: 2.500"), "Corrected calculator did not recover");
  check(!$("target-sg").hasAttribute("aria-invalid") && $("target-sg-error").hidden &&
    (await manual()).length === beforeAdvice, "Calculator recovery kept an error or fabricated an actual addition");
  $("clear-readings").click();
  for (const [ph, temperature, temperatureUnit] of [
    ["5.21", "68", "f"], ["5.32", "20.5", "c"], ["5.43", "", "f"], ["5.54", "21", "c"],
    ["5.65", "72.125", "f"], ["5.76", "", "c"], ["5.87", "22.75", "c"], ["5.98", "74.5", "f"],
  ]) {
    const reading = (await save("readings", {ph, "ph-temperature-unit": temperatureUnit, "ph-temperature": temperature}))[0];
    check(reading.kind === "ph" && reading.data.value === Number(ph) &&
      (temperature ? reading.data.temperature === Number(temperature) && reading.data.temperature_unit === temperatureUnit
        : !("temperature" in reading.data)), "An independent pH sample was converted or given an invented temperature");
  }
  await navigate("next", "boil");
  await navigate("next", "post_boil");
  await navigate("previous", "boil");
  await navigate("previous", "pre_boil");
  await choose("boil");
  check($("hops-area").open && $("vessel").value === "test-bk" && !$("additions-area").open, "Boil did not open Hops or close unused post-mash additions");
  input("hop-name", "Citra"); input("hop-amount", "1 0z");
  await reject("hops", "hop-amount", /0z.*typo.*oz/);
  input("hop-amount", "invalid");
  await reject("hops", "hop-amount", /1 oz or 28 g/);
  check(!$("hop-amount-error").textContent.includes("mL"), "Hop error offers a liquid-unit example");
  input("hop-amount", "2 mL");
  await reject("hops", "hop-amount", /weight unit/);
  input("hop-amount", "5 g");
  check(!$("hop-amount").hasAttribute("aria-invalid") && $("hop-amount-error").hidden &&
    $("hop-quantity-preview").textContent.includes("Will record: 5 g"),
    "Corrected hop weight contradicts its live preview with an old error");
  input("hop-amount", "5");
  await reject("hops", "hop-amount", /explicit g unit was removed/);
  await choose("post_boil"); await choose("boil");
  await reject("hops", "hop-amount", /explicit g unit was removed/);
  input("hop-amount", "2 mL");
  await reject("hops", "hop-amount", /weight unit/);
  input("hop-amount", "");
  const hops = (await save("hops", {"hop-name": "Citra", "hop-amount": "1.25", "alpha-acid": "12.3"}))[0];
  check(hops.data.unit === "oz" && hops.data.alpha_acid_percent === 12.3 && !$("alpha-acid").value &&
    hops.data.measurement_stage === "boil", "Hop weight default, stage or packet AA reset is incorrect");
  const unknownAA = (await save("hops", {"hop-name": "Unknown packet", "hop-amount": "28 g"}))[0];
  check(!("alpha_acid_percent" in unknownAA.data), "Unknown AA inherited the previous packet value");
  // No recipe linkage is fabricated by choosing a manual stage.
  check((await manual()).every(e => !e.data.recipe_prompt_id), "Manual work invented a recipe link");
  const activeRecipe = structuredClone(recipe); activeRecipe.steps[1].status = "A";
  await host({recipe: activeRecipe}); refresh();
  await wait(() => $("recipe-prompts").querySelector(".recipe-reminder"), "Recipe reminder missing");
  const reminder = $("recipe-prompts").querySelector(".recipe-reminder").dataset.promptId;
  $("recipe-prompts").querySelector("button").click();
  await wait(() => $("composer").dataset.context.startsWith(`recipe:${reminder}:`), "Reminder link not selected explicitly");
  check(currentStage() === "mash_start" && !$("context"), "Recipe link added a duplicate stage selector");
  const linked = (await save("note", {note: "Actual linked mash observation"}))[0];
  check(linked.data.recipe_prompt_id === reminder &&
    document.querySelector(`[data-prompt-id="${reminder}"]`).dataset.addressed === "true" &&
    (await state()).prompts[dayId].find(p => p.prompt_id === reminder).status === "pending",
    "Actual response did not resolve reminder visibly or fabricated dismissal");
  check($("recipe-reference-values").textContent.includes("4 L/kg") &&
    $("recipe-reference-values").textContent.includes("calcium 0") &&
    $("recipe-reference-values").textContent.includes("2 : 1"), "Known planned recipe facts, zero ions or Cl:SO4 direction are missing");
  // Offline capture is success, never a raw transport alert.
  originalFetch = window.fetch;
  window.fetch = (resource, options) => {
    const path = new URL(String(resource), location.href).pathname;
    return path.startsWith("/api/") ? Promise.reject(new TypeError("Failed to fetch")) : originalFetch(resource, options);
  };
  const beforeOffline = (await manual()).map(e => e.entry_id);
  input("volume", "20.125"); input("gravity", "12.5"); input("ph", "5.31");
  $("entry-form").requestSubmit();
  await wait(async () => (await manual()).filter(e => e.pending && !beforeOffline.includes(e.entry_id)).length === 3 &&
    $("status").textContent.includes("retry automatically"), "Offline bundle did not remain locally saved");
  let queued = (await state()).commands.find(c => c.kind === "entries");
  const ids = queued.payload.entries.map(e => e.entry_id);
  check(ids.length === 3 && $("error").hidden && $("save-status-brief").textContent.includes("Saved on this device") &&
    !document.body.textContent.includes("Failed to fetch"), "Expected offline capture showed a raw failure");
  check($("status").textContent.includes("1 saved change (3 entries) waiting to send") &&
    $("day-state").textContent.includes("1 saved change (3 entries) waiting to send") &&
    $("entry-count").textContent.includes("3 waiting to send"),
    "Offline status does not distinguish an atomic saved change from its entries");
  // The brew log: the server's entries oldest first, then the waiting ones in the order they were saved, each saying
  // so. It stays at its newest entry.
  const logOrder = () => [...$("entries").querySelectorAll("li[data-entry-id]")];
  const logged = logOrder(), onServer = (await state()).entries.filter(e => e.day_id === dayId && !e.pending);
  check(JSON.stringify(logged.slice(-3).map(row => row.dataset.entryId)) === JSON.stringify(ids) &&
    logged.slice(-3).every(row => row.classList.contains("pending") &&
      row.querySelector(".entry-sync").textContent === "\u25F7 Waiting to send") &&
    JSON.stringify(logged.slice(0, -3).map(row => row.dataset.entryId)) ===
      JSON.stringify(onServer.sort((a, b) => a.sequence - b.sequence).map(e => e.entry_id)) &&
    $("entries").scrollHeight - $("entries").scrollTop - $("entries").clientHeight < 24,
    "The brew log isn't oldest first with the waiting entries last, or isn't at its newest entry");
  input("note", "Meaningful offline draft"); await choose("last_runnings");
  check($("ph-temperature-unit").value === "c" && !$("note").value, "Fresh offline stage inherited a prior sample/note");
  await choose("mash_start");
  // Choose restores the deliberately linked stage, including its note draft.
  check($("composer").dataset.context.startsWith(`recipe:${reminder}:`) && $("note").value === "Meaningful offline draft",
    "Offline stage movement lost its explicit recipe link or draft");
  input("note", "");
  // A truncated acknowledgement must retain ALL IDs and raw sibling data.
  const networkFetch = originalFetch;
  window.fetch = async (resource, options) => {
    const response = await networkFetch(resource, options);
    if (String(resource).endsWith(`/api/days/${dayId}/entries`)) {
      const body = await response.json(); body.entries = body.entries.slice(0, 1);
      return new Response(JSON.stringify(body), {status: response.status, headers: {"Content-Type": "application/json"}});
    }
    return response;
  };
  refresh();
  await wait(() => !$("error").hidden && $("error").textContent.includes("exact saved entries"), "Protocol failure was silently treated as ordinary offline");
  queued = (await state()).commands.find(c => c.kind === "entries");
  check(JSON.stringify(queued.payload.entries.map(e => e.entry_id)) === JSON.stringify(ids) &&
    (await manual()).filter(e => ids.includes(e.entry_id)).every(e => e.pending), "Partial acknowledgement lost siblings or changed stable IDs");
  window.fetch = networkFetch; originalFetch = undefined;
  await wait(synced, "Automatic exact retry did not recover without an online event or button click");
  check((await manual()).filter(e => ids.includes(e.entry_id)).length === 3 &&
    (await manual()).filter(e => ids.includes(e.entry_id)).every(e => !e.pending) && $("error").hidden,
    "Retry duplicated/lost an entry or left stale protocol error");
  // A failed device write is not a successful capture; keep the draft and show a useful local error.
  const originalAdd = IDBObjectStore.prototype.add, beforeQuota = (await manual()).length;
  try {
    IDBObjectStore.prototype.add = function(...args) {
      if (this.name === "entries") throw new DOMException("Private full-storage fixture", "QuotaExceededError");
      return originalAdd.apply(this, args);
    };
    input("note", "Quota draft must survive"); $("note-form").requestSubmit();
    await wait(() => [...document.querySelectorAll(".field-error:not([hidden])")].some(n =>
      n.textContent.includes("Browser storage is full") && n.textContent.includes("local backup")), "Storage failure did not offer local recovery");
    check($("note").value === "Quota draft must survive" && (await manual()).length === beforeQuota &&
      !(await state()).commands.length && !$("note-save-status").textContent, "Storage failure cleared a draft, leaked a command or claimed success");
  } finally { IDBObjectStore.prototype.add = originalAdd; input("note", ""); }
  let backupBlob;
  const originalURL = URL.createObjectURL;
  try {
    URL.createObjectURL = blob => { backupBlob = blob; return originalURL(blob); };
    $("backup").click();
    await wait(() => !!backupBlob, "Local backup did not download");
    const backup = JSON.parse(await backupBlob.text());
    check(backup.entries.length === (await state()).entries.filter(e => e.day_id === dayId).length &&
      backup.entries.some(e => e.data.quantity_input === "2 scoops") &&
      backup.recipe_checkpoints.some(p => p.prompt_id === reminder) && Array.isArray(backup.pending_operations),
      "Local backup omitted actual raw/custom quantities, recipe links or queue provenance");
  } finally { URL.createObjectURL = originalURL; }
  // A day switch remembers context separately from drafts; finished historical facts stay frozen.
  await choose("last_runnings");
  await chooseVessel("test-bk");
  for (const [kind, values] of [
    ["readings", {volume: "12.5"}], ["addition", {"addition-name": "Gypsum", amount: "1 g"}],
    ["hops", {"hop-name": "Log boundary packet", "hop-amount": "2 g"}], ["note", {note: "Log boundary note"}],
  ]) await save(kind, values);
  const rememberedContext = (await state()).selectedContexts[dayId];
  check(rememberedContext.stage_id === "last_runnings", "Selected context did not persist in existing settings store");
  const oldId = storage.uuid();
  await storage.mergeSnapshot(db, {day: {day_id: oldId, name: "Private old log", status: "finished", started_at: "2020-01-01T00:00:00Z"},
    recipe_prompts: [{prompt_id: storage.uuid(), kind: "step", status: "pending", message: "Earlier actual readings were optional.",
      actions: ["volume", "note"], step_name: "Earlier boil", phase: "A", measurement_stage: "last_runnings"}],
    entries: [{entry_id: storage.uuid(), kind: "step", sequence: 1, occurred_at: "2020-01-01T00:00:00Z",
      data: {event: "recipe_observed", recipe: {name: "Old recipe", steps: [], reference_values: {water_grist_ratio: {l_per_kg: 3, us_qt_per_lb: 1.44}}}}}]});
  const oldLog = () => $("brews-body").querySelector(`button.brew-name[data-open="${oldId}"]`);
  $("show-brew-days").click();
  await wait(() => !$("log-history").hidden && oldLog(), "Old log did not render in Past brews");
  check($("log-title").textContent === "Private round two", "Showing Past brews unexpectedly opened a log");
  refresh(); await wait(synced, "Refresh while browsing Past brews failed");
  check(!$("log-history").hidden && oldLog() && $("log-title").textContent === "Private round two",
    "Automatic sync left Past brews or opened a log");
  oldLog().click();
  await wait(() => $("log-title").textContent === "Private old log", "Historical log did not select");
  check(!$("return-open").hidden && $("recording-fields").disabled &&
    $("recipe-status").textContent.includes("Old recipe") && $("recipe-reference-values").textContent.includes("3 L/kg") &&
    !$("recipe-reference-values").textContent.includes("4 L/kg"), "Historical log used today's unrelated live recipe facts");
  check($("recording-availability").textContent.includes("Return to open log") &&
    !$("recording-availability").textContent.includes("Start a new log"), "Finished-log guidance points to the disabled Start action");
  check(Object.values(statuses).every(id => !$(id).textContent && !$(`${id}-brief`).textContent),
    "Opening another log retained a previous log's save messages");
  check($("prompt-count").textContent === "1 unaddressed" &&
    !$("recipe-work").querySelector(".recipe-reminder button") &&
    !$("recording-context").textContent.includes("Use Link this reminder") &&
    $("recipe-prompts").textContent.includes("Earlier boil"),
    "Closed log shows waiting actions or live response instructions");
  $("return-open").click();
  await wait(() => $("composer").dataset.context === "manual:last_runnings" && $("vessel").value === "test-bk", "Return to open log did not restore its stage/vessel");
  check(Object.values(statuses).every(id => !$(id).textContent && !$(`${id}-brief`).textContent),
    "Returning to the open log resurrected old form receipts");
  // Intentional dismissal still syncs and remains distinct from an actual response.
  const boilRecipe = structuredClone(recipe); boilRecipe.steps[1].status = "D"; boilRecipe.steps[2].status = "A";
  await host({recipe: boilRecipe}); refresh();
  await wait(() => [...document.querySelectorAll(".recipe-reminder")].some(n => n.textContent.includes("Dismiss reminder") && n.textContent.includes("Boil")), "Boil reminder missing");
  const pendingBoil = [...document.querySelectorAll(".recipe-reminder")].find(n => n.textContent.includes("Dismiss reminder") && n.textContent.includes("Boil"));
  const boilPromptId = pendingBoil.dataset.promptId;
  [...pendingBoil.querySelectorAll("button")].find(b => b.textContent === "Dismiss reminder").click();
  await wait(async () => await synced() && (await state()).prompts[dayId].find(p => p.prompt_id === boilPromptId).status === "dismissed", "Explicit dismissal failed");
  await choose("pre_boil");
  $("clear-readings").click();
  input("amount", ""); input("addition-name", ""); input("hop-name", ""); input("hop-amount", ""); input("note", "");
  const unknownRecipe = structuredClone(recipe);
  unknownRecipe.basic = {name: "Native recipe with no explicit water facts", author: "Private fixture",
    desc: "Prose mentions mash water 20 L, 5 kg grain and 150 ppm chloride; do not infer structured values."};
  await host({recipe: unknownRecipe}); refresh();
  await wait(() => $("recipe-status").textContent.includes(unknownRecipe.basic.name), "Native recipe without reference data did not refresh");
  check(!$("recipe-reference-values").textContent && $("recipe-reference-availability").textContent.includes("unavailable"),
    "Native recipe prose/batch information fabricated water facts");
  await host({recipe: {basic: {name: "Sparge-only explicit recipe", brewing_reference: {
    sparge_water: {value: 20, unit: "l"},
  }}, steps: []}});
  refresh();
  await wait(() => $("recipe-reference-values").textContent.includes("Planned sparge water: 20 L."),
    "Known sparge water was omitted from planned recipe facts");
  check(!$("recipe-reference-values").textContent.includes("Planned mash water") &&
    !$("recipe-reference-values").textContent.includes("Planned water/grist") &&
    $("recipe-reference-availability").textContent.includes("not both known") &&
    !$("recipe-reference-availability").textContent.includes("No explicit planned water facts"),
    "Sparge-only facts invented a mash ratio or contradicted their own availability");
  await host({recipe}); refresh(); await wait(synced, "Recipe fixture restoration failed");
  // The brew log: an opened entry stays open across redraws. Reading further up, new entries are counted on a button
  // below, which goes down to them; at the bottom the log keeps to the newest. Its first line is today's date.
  const list = $("entries"), atNewest = () => list.scrollHeight - list.scrollTop - list.clientHeight < 24;
  list.style.maxHeight = "10rem";
  try {
    const first = logOrder()[0];
    first.querySelector("summary").click();
    await sleep(50);
    list.scrollTop = 0;
    list.dispatchEvent(new Event("scroll"));
    // Whatever comes in from here on is new to the brewer: the note, and any step CraftBeerPi reports meanwhile.
    const before = new Set(logOrder().map(row => row.dataset.entryId));
    const added = () => logOrder().filter(row => !before.has(row.dataset.entryId)).length;
    await save("note", {note: "Brew log check: read further up"});
    const where = () => `button ${$("log-newer").hidden ? "hidden" : `"${$("log-newer").textContent}"`}, log at ` +
      `${list.scrollTop} of ${list.scrollHeight} in ${list.clientHeight}, ${added()} added`;
    await wait(() => added() >= 1 && !$("log-newer").hidden &&
      $("log-newer").textContent === `\u2193 ${added()} new ${added() === 1 ? "entry" : "entries"}`,
      "The brew log didn't count the new entries while it was scrolled up")
      .catch(error => { throw new Error(`${error.message}: ${where()}`); });
    check(list.scrollTop < 2 && logOrder()[0].dataset.entryId === first.dataset.entryId &&
      logOrder()[0].querySelector("details").open,
      "The brew log moved, or closed the opened entry, when a new one came in");
    $("log-newer").click();
    await wait(() => $("log-newer").hidden && atNewest(), "The new-entries button didn't go to the newest entry");
    await save("note", {note: "Brew log check: at the newest"});
    await wait(() => atNewest() && $("log-newer").hidden && logOrder().some(row =>
      row.querySelector(".entry-data").textContent.endsWith("Brew log check: at the newest")),
      "At its newest entry, the brew log didn't keep to the newest");
    const today = `${new Intl.DateTimeFormat(undefined, {weekday: "short", month: "short", day: "numeric"})
      .format(new Date())} (today)`;
    check(list.firstElementChild.classList.contains("log-day") && list.firstElementChild.textContent === today,
      `The brew log doesn't start with today's date line: "${list.firstElementChild.textContent}"`);
  } finally {
    list.style.maxHeight = "";
    logOrder()[0]?.querySelector("details")?.removeAttribute("open");
  }
  window.brewscribePrivateTest = {dayId, oldId, reminder, manualCount: (await manual()).length, checks: assertionCount};
  result.dataset.passed = "true";
  result.textContent = "PASS: fixed forms, local field feedback/focus, ingredient guard/custom units/typos, explicit unit confirmation, independent preferred samples/drafts, planned historical facts, one ordered stage choice, actual reminder responses, stable atomic offline queue/exact retry, return to open log, AA packet reset, precise SG/raw values and accessible controls.";
} catch (error) {
  result.dataset.passed = "false"; result.textContent = `FAIL: ${error.stack || error.message}`; throw error;
} finally {
  if (originalFetch) window.fetch = originalFetch;
  db?.close();
}
