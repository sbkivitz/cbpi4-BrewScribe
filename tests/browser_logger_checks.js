import * as storage from "/storage.js";
const $ = id => document.getElementById(id);
let db, checks = 0;
const check = (condition, message) => { checks++; if (!condition) throw new Error(message); };
const state = () => storage.localState(db);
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
const recipe = {basic: {name: "Logger regression recipe"}, steps: [
  {id: "logger-in", name: "MashIn", type: "MashInStep", status: "D", props: {Kettle: "logger-mash"}},
  {id: "logger-rest", name: "Saccharification", type: "MashStep", status: "A", props: {Kettle: "logger-mash"}},
  {id: "logger-boil", name: "Boil", type: "BoilStep", status: "I", props: {
    Kettle: "logger-bk", Timer: 60, Hop_1: 15, Hop_1_text: "2 oz Citra",
    Hop_2: 5, Hop_2_text: "2 oz Citra", Hop_3: 15, Hop_3_text: "1 Whirlfloc Tablet",
  }},
]};
async function host() {
  const response = await fetch("/__tests__/host", {method: "POST",
    headers: {"Content-Type": "application/json"}, body: JSON.stringify({recipe,
      vessels: [{id: "logger-hlt", name: "HLT"}, {id: "logger-mash", name: "Mash Tun"},
        {id: "logger-bk", name: "Boil Kettle"}]})});
  if (!response.ok) throw new Error("Private logger fixture failed");
  window.dispatchEvent(new Event("online"));
}
export async function runLoggerCase(which) {
  db ||= await storage.openDatabase("brewscribe:/");
  if (which === "setup") {
    await host();
    await wait(async () => (await state()).recipe?.name === recipe.basic.name && await synced(),
      "Private logger recipe did not load");
  } else if (which === "first-viewport") {
    await wait(async () => $("stage-title").textContent === "Saccharification" && await synced(),
      "Logger did not open the current recipe step");
    check($("vessel").value === "logger-mash", "Initial logger has the wrong actual vessel");
    const fixtureBanner = $("test-fixture-banner");
    const hidden = fixtureBanner.hidden;
    fixtureBanner.hidden = true;
    try {
      for (const id of ["volume", "gravity", "ph", "save"]) {
        const box = $(id).getBoundingClientRect();
        check(box.top >= 0 && box.bottom <= innerHeight, `${id} is outside the first ${innerWidth}x${innerHeight} viewport`);
      }
    } finally {
      fixtureBanner.hidden = hidden;
    }
    check(!$("gravity-number-unit").textContent.includes("choose") &&
      $("gravity-number-unit").textContent.includes("Bx"), "The collapsed format settings hide the active gravity unit");
    check($("volume-number-unit").textContent.trim().length > 2, "The volume input has no visible unit");
  } else if (which === "destination") {
    const context = $("save-status-context"), box = context.getBoundingClientRect();
    check(context.textContent.includes("Mash Tun") &&
      context.textContent.includes("Saccharification") &&
      box.top >= 0 && box.bottom <= innerHeight, "Scrolled Save does not retain its actual stage/vessel context");
    const visibleName = document.createRange();
    visibleName.setStart(context.firstChild, 0);
    visibleName.setEnd(context.firstChild, "Mash Tun".length);
    check(context.textContent.startsWith("Mash Tun") && visibleName.getBoundingClientRect().right <= box.right,
      "The actual vessel name is truncated behind the recipe-step text");
    check($("save").getAttribute("aria-describedby").includes("reading-destination"),
      "Save lost its full accessible destination");
    const save = $("save").getBoundingClientRect(), field = $("ph").getBoundingClientRect();
    check(field.top >= Math.max(save.bottom, box.bottom) + 3 && field.bottom <= innerHeight,
      "The compact save/context row covers the active field");
  } else if (which === "sg-first" || which === "sg-second") {
    const value = which === "sg-first" ? "1.0496" : "1.0524";
    input("instrument", "hydrometer"); input("scale", "sg");
    input("gravity", value); input("gravity-temperature", "68");
    $("entry-form").requestSubmit();
    await wait(async () => (await state()).entries.some(entry => entry.kind === "gravity" &&
      entry.data.value === Number(value) && !entry.pending) && await synced(),
      "Exact SG reading was not acknowledged");
    const entry = (await state()).entries.find(entry => entry.kind === "gravity" &&
      entry.data.value === Number(value));
    const row = [...$("entries").children].find(row => row.dataset.entryId === entry.entry_id);
    check(row.querySelector(".entry-data").textContent.includes(`${value} SG`),
      `Recent activity rounds exact recorded SG ${value}`);
    check($("save-status").textContent.includes(`${value} SG`), "Visible record and save receipt disagree");
  } else if (which === "timing") {
    recipe.steps[1].status = "D"; recipe.steps[2].status = "A";
    await host();
    await wait(async () => $("stage-title").textContent === "Boil" && await synced(),
      "Logger did not follow the current boil step");
    const buttons = [...$("recipe-hop-choices").querySelectorAll("button")];
    check(buttons.length === 2 && buttons[0].textContent.includes("15 min before boil ends") &&
      buttons[1].textContent.includes("5 min before boil ends"), "Repeated hop slots hide their explicit recipe times");
    check(buttons.every(button => button.textContent.includes("2 oz") && !button.disabled),
      "Recipe time changed a dose or one-click availability");
    const fining = [...$("recipe-addition-choices").querySelectorAll("button")][0];
    check(fining.textContent.includes("1 tablet") && fining.textContent.includes("15 min before boil ends"),
      "Whirlfloc timing or tablet identity was lost");
    buttons[0].click();
    await wait(async () => (await state()).entries.some(entry => entry.data.recipe_hop_key ===
      "logger-boil:Hop_1_text" && !entry.pending) && await synced(), "Timed choice did not acknowledge the same recipe slot");
  } else throw new Error("Unknown logger test: " + which);
  return {passed: true, checks};
}
