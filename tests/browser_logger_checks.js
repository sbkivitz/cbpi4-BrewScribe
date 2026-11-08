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
      for (const id of ["volume", "gravity", "ph", "gravity-temperature", "ph-temperature", "save", "quick-note", "note"]) {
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
  } else if (which === "fining-guard") {
    $("other-hops").open = true;
    input("hop-name", "Whirfloc"); input("hop-amount", "1 g");
    const before = (await state()).entries.length;
    $("hops-form").requestSubmit();
    await wait(() => $("hop-name-error")?.textContent.includes("tablet"),
      "Known tablet fining was accepted through manual Hops");
    check((await state()).entries.length === before && $("hop-name").value === "Whirfloc" &&
      $("hop-amount").value === "1 g", "Rejected fining changed records or discarded typed fields");
  } else if (which === "fining-clear") {
    input("hop-name", ""); input("hop-amount", "");
  } else if (which === "notes-handoff") {
    input("volume", "7.65");
    $("quick-note").click();
    check($("note").checkVisibility() && document.activeElement === $("note"),
      "First-screen Notes action did not focus the visible independent form");
    input("note", "Private note with an unfinished volume");
    $("note-form").requestSubmit();
    await wait(async () => !$("note").value && document.body.dataset.editingForm === "entry-form" &&
      await synced(), "Successful note save did not hand back the remaining readings");
    check($("volume").value === "7.65" && getComputedStyle($("reading-actions")).visibility === "visible",
      "Note completion hides remaining readings or discards their draft");
    input("note", "A second private note");
    check(!$("note-save-status").textContent && !$("note-save-status-brief").textContent &&
      !$("note-draft-state").hidden, "An old Synced receipt appears to acknowledge the new unsaved note");
    check(document.body.dataset.editingForm === "note-form" &&
      getComputedStyle($("reading-actions")).visibility === "hidden",
      "Typing another note exposes the wrong reading Save");
    $("note-form").requestSubmit();
    await wait(async () => !$("note").value && await synced(), "Second independent note did not save");
    $("entry-form").requestSubmit();
    await wait(async () => !$("volume").value && await synced(), "Retained volume draft did not save");
  } else if (which === "chronological-notes") {
    const expected = ["strike_water", "mash_start", "mash_end", "first_runnings", "last_runnings",
      "pre_boil", "boil", "post_boil", "transfer"];
    check([...$("brew-step-list").children].map(item => item.dataset.step).join() === expected.join(),
      "The journal does not present recording steps in chronological order");
    const additions = (await state()).entries.filter(entry => entry.kind === "addition").length;
    for (const stage of expected) {
      const row = [...$("brew-step-list").children].find(item => item.dataset.step === stage);
      row.querySelector("button").click();
      await wait(async () => (await state()).selectedContexts[(await state()).selected]?.stage_id === stage &&
        row.getAttribute("aria-current") === "step" && await synced(), "Chronological step did not open: " + stage);
      check($("note").checkVisibility() && row.contains($("note")) &&
        $("notes-area").tagName === "SECTION", "The note box is hidden or absent in step " + stage);
      input("vessel", "");
      const text = stage === "boil" ? "Forgot to add Whirlfloc." : `Private observation for ${stage}`;
      input("note", text);
      check(!$("note-draft-state").hidden && !$("note-save-status-brief").textContent,
        "A new step note is presented as already saved");
      $("note-form").requestSubmit();
      await wait(async () => (await state()).entries.some(entry => entry.kind === "note" &&
        entry.data.text === text && entry.data.measurement_stage === stage && !entry.pending) &&
        await synced(), "A vessel-free note was not saved to step " + stage);
    }
    check((await state()).entries.filter(entry => entry.kind === "addition").length === additions,
      "A note about missing Whirlfloc recorded an ingredient addition");
  } else if (which === "pause") {
    recipe.steps[2].status = "D";
    recipe.steps.push({id: "logger-hold", name: "Cooling-water readiness", type: "CustomStep",
      status: "A", props: {Kettle: "logger-bk"}});
    await host();
    await wait(() => !$("confirm-recipe").hidden && !$("confirm-recipe").disabled,
      "Changed private recipe cannot be explicitly confirmed");
    $("confirm-recipe").click();
    await wait(async () => $("stage-title").textContent === "Cooling-water readiness" && await synced(),
      "Named generic recipe step was not shown");
    input("note", "Observation while following is paused");
    const dayId = (await state()).selected, link = (await state()).recipeLinks[dayId].entry_id;
    $("stop-following").click();
    await wait(async () => (await state()).selectedContexts[dayId]?.follow_recipe === false,
      "Automatic following did not pause");
    check((await state()).recipeLinks[dayId].entry_id === link && $("note").value.includes("paused"),
      "Pause unlinked the confirmed recipe or discarded the observation draft");
    $("note-form").requestSubmit();
    await wait(async () => (await state()).entries.some(entry => entry.kind === "note" &&
      entry.data.text === "Observation while following is paused" && !entry.pending) && await synced(),
      "Paused observation did not save");
    check((await state()).entries.find(entry => entry.data.text ===
      "Observation while following is paused").data.recipe_link_id === link,
      "Paused observation lost its confirmed recipe association");
    recipe.steps[3].status = "D"; recipe.steps[2].status = "A";
    await host(); await wait(synced, "Private recipe advancement did not synchronize");
    check($("stage-title").textContent === "Cooling-water readiness",
      "Recipe advancement moved a paused worksheet");
  } else if (which === "paused-restored") {
    await wait(synced, "Reloaded logger did not synchronize");
    const saved = await state();
    check(saved.selectedContexts[saved.selected]?.follow_recipe === false &&
      saved.recipeLinks[saved.selected].recipe !== null, "Reload forgot pause or removed the recipe");
    check($("stage-title").textContent === "Cooling-water readiness" &&
      $("recipe-link-status").textContent.includes("paused"),
      "Reload replaced the named paused worksheet with a general or current step");
  } else throw new Error("Unknown logger test: " + which);
  return {passed: true, checks};
}
