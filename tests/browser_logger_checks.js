import * as storage from "/storage.js";
import {gravityScales} from "/math.js";
import {chooseWorksheet} from "/__tests__/stages.js";
const $ = id => document.getElementById(id);
let db, checks = 0, strikeScroll, waterFlowScroll, waterFlowHltId, waterFlowPhId;
let stickyStageContext, stickyRecipe;
const check = (condition, message) => { checks++; if (!condition) throw new Error(message); };
const state = () => storage.localState(db);
const currentEntries = async () => {
  const saved = await state();
  return saved.entries.filter(entry => entry.day_id === saved.selected);
};
const wait = async (condition, message) => {
  window.brewscribeTestPhase = message;
  const until = performance.now() + 40000;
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
// Follow recipe, then wait until BrewScribe really follows again. The title alone can't tell: Early mash chosen by hand
// and Early mash reached by following are both "2 · Early mash".
async function followAgain(message) {
  $("follow-current-step").click();
  await wait(async () => {
    const saved = await state();
    return $("follow-state").dataset.state === "following" && $("stage-title").textContent === "2 · Early mash" &&
      saved.selectedContexts[saved.selected]?.follow_recipe === true;
  }, message);
}
export async function runLoggerCase(which) {
  db ||= await storage.openDatabase("brewscribe:/");
  if (which === "setup") {
    await host();
    await wait(async () => (await state()).recipe?.name === recipe.basic.name && await synced(),
      "Private logger recipe did not load");
  } else if (which === "first-viewport") {
    await document.fonts.ready;
    await wait(async () => $("stage-title").textContent === "2 · Early mash" &&
      $("stage-position").textContent === "CraftBeerPi step: Saccharification" && await synced(),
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
  } else if (which === "theme") {
    for (const [family, weights] of [["Barlow", [400, 500, 600]], ["Barlow Condensed", [500, 600, 700]]]) {
      for (const weight of weights) {
        const faces = await document.fonts.load(`${weight} 16px "${family}"`, "BrewScribe SG °Bx °P Ā ắ");
        check(faces.length > 0 && faces.every(face => face.status === "loaded"),
          `Bundled ${family} ${weight} did not load from the local font assets`);
      }
    }
    const luminance = color => {
      const channels = color.match(/[\d.]+/g).slice(0, 3).map(Number).map(value => value / 255)
        .map(value => value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4);
      return channels[0] * .2126 + channels[1] * .7152 + channels[2] * .0722;
    };
    const contrast = (foreground, background) => {
      const pair = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
      return (pair[0] + .05) / (pair[1] + .05);
    };
    const background = element => {
      for (let node = element; node; node = node.parentElement) {
        const color = getComputedStyle(node).backgroundColor;
        if (color !== "rgba(0, 0, 0, 0)" && color !== "transparent") return color;
      }
      throw new Error("A themed element has no opaque background");
    };
    check(getComputedStyle(document.documentElement).colorScheme === "dark" &&
      getComputedStyle(document.body).backgroundColor === "rgb(15, 22, 29)" &&
      getComputedStyle($("gravity")).backgroundColor === "rgb(3, 6, 9)",
      "BrewScribe is not using the actual Brew Day slate and black-face palette");
    for (const element of [document.body, $("ph-help"), $("clock-warning"), $("gravity"), $("note"),
      $("save"), $("next-stage"), $("jump-history")]) {
      check(contrast(getComputedStyle(element).color, background(element)) >= 4.5,
        `${element.id || "body"} text has insufficient dark-theme contrast`);
    }
    check(contrast(getComputedStyle($("gravity"), "::placeholder").color, background($("gravity"))) >= 4.5,
      "Reading placeholders are too faint on the dark input face");
    check(contrast(getComputedStyle($("gravity")).borderTopColor, background($("gravity"))) >= 3,
      "Dark reading controls have insufficient edge contrast");
    input("ph", "15"); $("entry-form").requestSubmit();
    await wait(() => $("ph-error") && !$("ph-error").hidden, "Dark-theme error state was not shown");
    check(contrast(getComputedStyle($("ph-error")).color, background($("ph-error"))) >= 4.5,
      "Field error text has insufficient dark-theme contrast");
    $("clear-readings").click();
  } else if (which === "sticky-stage-ready") {
    await chooseWorksheet("mash_end");
    await chooseWorksheet("mash_start");
    input("note", "Keep this note while changing the recording stage");
    stickyStageContext = $("composer").dataset.context;
    stickyRecipe = JSON.stringify((await state()).recipe);
    document.activeElement?.blur();
    window.scrollTo(0, document.documentElement.scrollHeight);
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    check($("next-stage").closest(".app-navigation") && !$("stage-actions").hidden,
      "Stage navigation is not in the persistent app bar");
    const box = $("next-stage").getBoundingClientRect(), x = box.x + box.width / 2, y = box.y + box.height / 2;
    check(box.top >= 0 && box.bottom <= innerHeight && document.elementFromPoint(x, y) === $("next-stage"),
      `Next stage is not reachable at the bottom of ${innerWidth}x${innerHeight}`);
    return {passed: true, checks, point: {x, y}};
  } else if (which === "sticky-stage-next") {
    await wait(() => $("composer").dataset.context !== stickyStageContext,
      "The native persistent Next stage button did not navigate");
    check(!$("note").value && JSON.stringify((await state()).recipe) === stickyRecipe,
      "Changing recording stages moved the note or changed CraftBeerPi's recipe");
    window.scrollTo(0, document.documentElement.scrollHeight);
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const box = $("previous-stage").getBoundingClientRect(), x = box.x + box.width / 2, y = box.y + box.height / 2;
    check(box.top >= 0 && box.bottom <= innerHeight && document.elementFromPoint(x, y) === $("previous-stage"),
      `Previous stage is not reachable at the bottom of ${innerWidth}x${innerHeight}`);
    return {passed: true, checks, point: {x, y}};
  } else if (which === "sticky-stage-returned") {
    await wait(() => $("composer").dataset.context === stickyStageContext &&
      $("note").value === "Keep this note while changing the recording stage",
      "Persistent stage navigation lost the original note draft or stage");
    check(JSON.stringify((await state()).recipe) === stickyRecipe, "Worksheet navigation operated the recipe");
    input("note", "");
    await followAgain("Persistent navigation did not restore live following for the remaining fixture");
  } else if (which === "linked-gravity") {
    const field = scale => $("scale").value === scale ? $("gravity")
      : [...$("gravity-scale-fields").querySelectorAll("input")].find(input => input.dataset.scale === scale);
    input("instrument", "refractometer"); input("scale", "brix"); input("gravity", "13.2");
    check(field("sg").value === "1.053" &&
      Number(field("plato").value) === 13.2, "Brix does not populate both linked scales");
    for (const raw of ["1.0496", "1.0524"]) {
      input(field("sg").id, raw);
      check(field("sg").value === raw && Number($("gravity-range").value) > 10 &&
        Number(field("plato").value) > 10, "Typing SG did not update Brix, Plato and their shared slider");
      const before = (await currentEntries()).filter(entry => entry.kind === "gravity").length;
      $("entry-form").requestSubmit();
      await wait(async () => (await currentEntries()).filter(entry => entry.kind === "gravity").length === before + 1 &&
        await synced(), "Linked SG did not save exactly one observation");
      const actual = (await currentEntries()).find(entry => entry.kind === "gravity" &&
        entry.data.scale === "sg" && entry.data.value === Number(raw));
      check(!!actual && actual.data.instrument === "refractometer" &&
        $("save-status-brief").textContent.includes(`${raw} SG`), "Entered SG was replaced by calculated Brix in the record");
      check([...$("gravity-scale-fields").querySelectorAll("input")].every(input => !input.value),
        "Saving one gravity observation left calculated values looking unsaved");
    }
    input(field("plato").id, "12.3456");
    input("gravity-temperature", "68");
    const slider = $("gravity-range"), beforeTouch = $("gravity").value;
    slider.dispatchEvent(new PointerEvent("pointerdown", {pointerType: "touch", bubbles: true}));
    input(slider.id, "14.1");
    slider.dispatchEvent(new PointerEvent("pointercancel", {pointerType: "touch", bubbles: true}));
    check(field("plato").value === "12.3456" && $("gravity").value === beforeTouch &&
      $("gravity-linked-status").textContent.includes("12.3456 °P"),
      "Canceling a touch-slider gesture lost the original Plato observation");
    await chooseWorksheet("mash_end");
    await chooseWorksheet("mash_start");
    check(field("plato").value === "12.3456" && $("gravity-linked-status").textContent.includes("12.3456 °P") &&
      $("gravity-temperature").value === "68", "A stage round trip lost the entered Plato scale, precision or sample");
    $("entry-form").requestSubmit();
    await wait(async () => (await currentEntries()).some(entry => entry.kind === "gravity" &&
      entry.data.scale === "plato" && entry.data.value === 12.3456 && !entry.pending) &&
      await synced(), "Plato was not saved in its original scale");
    check($("save-status-brief").textContent.includes("12.3456 °P") &&
      (await currentEntries()).find(entry => entry.kind === "gravity" && entry.data.scale === "plato").data.temperature === 68,
      "Plato receipt or independent sample was mislabeled");
    input("volume", "5");
    input(field("plato").id, "-1");
    const beforeInvalid = (await currentEntries()).length;
    $("entry-form").requestSubmit();
    await wait(() => document.getElementById(`${field("plato").id}-error`)?.textContent.includes("0 to 100"),
      "Invalid Plato did not get a local validation error");
    check((await currentEntries()).length === beforeInvalid && field("plato").value === "-1",
      "An invalid linked scale was saved or the typed value was discarded");
    $("clear-readings").click();
    input("scale", "sg");
    input(field("brix").id, "13.2");
    check($("gravity").value === "1.053" && field("plato").value === "13.2",
      "The SG slider scale did not display a calculated SG with exactly three decimals");
    $("entry-form").requestSubmit();
    await wait(async () => (await currentEntries()).some(entry => entry.kind === "gravity" &&
      entry.data.scale === "brix" && entry.data.value === 13.2 && !entry.pending) && await synced(),
      "Rounded SG display replaced the original Brix measurement");
    input("gravity", "1.053");
    $("gravity-range").nextElementSibling.click();
    check($("gravity").value === "1.054", "The SG fine adjustment exceeded three decimals");
    $("clear-readings").click();
    input(field("brix").id, "1.050");
    $("entry-form").requestSubmit();
    await wait(() => document.getElementById(`${field("brix").id}-error`)?.textContent.includes("Specific Gravity"),
      "An SG-shaped number in the linked Brix field bypassed the scale warning");
    check(!$("gravity-confirm-sample").hidden && $("gravity-confirm-sample").textContent.includes("1.050 °Bx"),
      "The linked Brix confirmation did not name the original entered scale");
    $("clear-readings").click();
    input(field("sg").id, "1.05");
    input(field("sg").id, "");
    check([...$("gravity-scale-fields").querySelectorAll("input")].every(input => !input.value),
      "Clearing one scale left stale calculated observations");
    input("scale", "sg");
    input(field("brix").id, "45");
    check($("gravity-linked-status").textContent.includes("0 to 40") && $("gravity-range").disabled,
      "Out-of-conversion-range Brix produced a fabricated equivalent");
    $("entry-form").requestSubmit();
    await wait(async () => (await currentEntries()).some(entry => entry.kind === "gravity" &&
      entry.data.scale === "brix" && entry.data.value === 45 && !entry.pending) && await synced(),
      "A valid raw Brix outside the conversion range was discarded");
    input("scale", "brix");
    input("gravity", "13.2");
    $("gravity-range").focus();
    return {passed: true, checks};
  } else if (which === "linked-slider") {
    check(Number($("gravity").value) > 13.2 &&
      $("gravity-equivalent-1").value === gravityScales(Number($("gravity").value), "brix").sg.toFixed(3) &&
      Number($("gravity-equivalent-2").value) === Number($("gravity").value),
      "The actual shared slider did not update all three scales");
    const cells = [...$("gravity-scale-fields").children].map(cell => cell.querySelector("label").textContent.trim());
    check(cells[0].includes("SG") && cells[1].includes("Bx") && cells[2].includes("P"),
      "Visual and keyboard order are not SG, Brix, Plato");
    $("clear-readings").click();
    await followAgain("Gravity fixture did not resume the live recipe after its draft round trip");
  } else if (which === "linked-offline-save") {
    input("instrument", "refractometer");
    const plato = [...$("gravity-scale-fields").querySelectorAll("input")].find(input => input.dataset.scale === "plato");
    input(plato.id, "13.234567");
    $("entry-form").requestSubmit();
    await wait(async () => (await currentEntries()).some(entry => entry.kind === "gravity" &&
      entry.data.scale === "plato" && entry.data.value === 13.234567 && entry.pending),
      "Offline Plato entry did not reach the durable local queue");
    const queued = await state();
    check(queued.commands.length === 1, "One offline gravity save produced multiple commands");
    return {passed: true, checks, commands: queued.commands,
      entry: queued.entries.find(entry => entry.kind === "gravity" && entry.data.scale === "plato" &&
        entry.data.value === 13.234567)};
  } else if (which === "destination") {
    const context = $("save-status-context"), box = context.getBoundingClientRect();
    check(context.textContent.includes("Mash Tun") &&
      context.textContent.includes("Early mash") &&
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
      `The compact save/context row covers the active field: ${JSON.stringify({save: [save.top, save.bottom],
        context: [box.top, box.bottom], field: [field.top, field.bottom], row: $("reading-actions").innerText.slice(0, 200)})}`);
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
    check($("save-status-brief").textContent.includes(`${value} SG`), "Visible record and save receipt disagree");
  } else if (which === "timing") {
    recipe.steps[1].status = "D"; recipe.steps[2].status = "A";
    await host();
    await wait(async () => $("stage-title").textContent === "7 · Boil" && await synced(),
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
      getComputedStyle($("reading-actions")).position === "static",
      "Typing another note leaves the reading Save pinned to the top");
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
  } else if (which === "inline-strike-ready") {
    const row = [...$("brew-step-list").children].find(item => item.dataset.step === "strike_water");
    row.querySelector("button").click();
    await wait(async () => $("composer").dataset.stage === "strike_water" && await synced(),
      "Strike-water inline-entry fixture did not open");
    input("vessel", "logger-hlt");
    await wait(synced, "Strike-water vessel choice did not settle");
    $("phase-water-shortcuts").scrollIntoView({block: "start", behavior: "instant"});
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const gypsum = [...$("water-presets").querySelectorAll("button")].find(button => button.textContent === "Gypsum");
    const box = gypsum.getBoundingClientRect(), amount = $("amount").getBoundingClientRect();
    check($("additions-area").parentElement === $("phase-water-shortcuts"),
      "Strike-water quantity entry remains in a distant section");
    check(box.top >= 0 && box.bottom <= innerHeight && amount.top >= 0 && amount.bottom <= innerHeight,
      "Ingredient button and inline quantity do not share the laptop viewport");
    const point = {x: box.x + box.width / 2, y: box.y + box.height / 2};
    check(document.elementFromPoint(point.x, point.y) === gypsum, "Gypsum is not the real pointer hit target");
    strikeScroll = scrollY;
    return {passed: true, checks, point};
  } else if (which === "inline-strike-entered") {
    await wait(() => document.activeElement === $("amount") && $("addition-name").value === "Gypsum",
      "Gypsum did not focus its inline amount field");
    check(Math.abs(scrollY - strikeScroll) <= 24, "Selecting Gypsum jumps away from its strike-water controls");
    check(!$("amount").value, "Selecting Gypsum invented a dose");
    input("amount", "3 g");
    const box = $("save-addition").getBoundingClientRect(), amount = $("amount").getBoundingClientRect();
    check(box.top >= 0 && box.bottom <= innerHeight && amount.top >= 0 && amount.bottom <= innerHeight,
      "Inline amount and Save addition do not remain together");
    return {passed: true, checks, point: {x: box.x + box.width / 2, y: box.y + box.height / 2}};
  } else if (which === "inline-strike-saved") {
    await wait(async () => (await currentEntries()).some(entry => entry.kind === "addition" &&
      entry.data.name === "Gypsum" && entry.data.amount === 3 && entry.data.unit === "g" &&
      entry.data.measurement_stage === "strike_water" && entry.data.vessel_id === "logger-hlt" &&
      !entry.pending) && await synced(), "Inline Gypsum save lost amount, unit, stage or vessel identity");
    check(!$("amount").value && $("addition-save-status-brief").textContent.includes("on the server"),
      "Inline quantity did not clear only after an actual save receipt");
  } else if (which === "pause") {
    recipe.steps[2].status = "D";
    recipe.steps.push({id: "logger-hold", name: "Cooling-water readiness", type: "CustomStep",
      status: "A", props: {Kettle: "logger-bk"}});
    await host();
    await wait(() => !$("confirm-recipe").hidden && !$("confirm-recipe").disabled,
      "Changed private recipe cannot be explicitly confirmed");
    $("confirm-recipe").click();
    // A recipe step without its own stage opens the stage it belongs to, under its own name (the critique's issue 1).
    await wait(async () => $("stage-title").textContent === "8 · After boil" &&
      $("stage-position").textContent === "CraftBeerPi step: Cooling-water readiness" && await synced(),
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
    check($("stage-title").textContent === "8 · After boil" && $("stage-position").textContent === "CraftBeerPi is at Boil",
      "Recipe advancement moved a paused worksheet");
  } else if (which === "paused-restored") {
    await wait(synced, "Reloaded logger did not synchronize");
    const saved = await state();
    check(saved.selectedContexts[saved.selected]?.follow_recipe === false &&
      saved.recipeLinks[saved.selected].recipe !== null, "Reload forgot pause or removed the recipe");
    check($("stage-title").textContent === "8 · After boil" &&
      $("recipe-link-status").textContent.includes("Not following the recipe"),
      "Reload replaced the named paused worksheet with a general or current step");
  } else if (which === "water-flow-ready") {
    $("close").click();
    await wait(async () => !$("start-panel").hidden && await synced(), "Previous private log did not finish");
    recipe.steps[0] = {id: "logger-heat", name: "Heat water in mash kettle", type: "HeatStep",
      status: "D", props: {Kettle: "logger-mash"}};
    await host(); await wait(synced, "User water-process fixture did not settle");
    input("brew-name", "HLT preparation and mash adjustment");
    $("start-use-recipe").checked = true;
    $("start-form").requestSubmit();
    await wait(async () => $("stage-title").textContent === "2 · Early mash" && await synced(),
      "Water-process brew did not open Early mash");
    const names = [...$("water-presets").querySelectorAll("button")].map(button => button.textContent);
    check(names.includes("Lactic acid") && names.includes("Phosphoric acid") &&
      !names.some(name => ["Gypsum", "Calcium chloride", "Campden tablet"].includes(name)),
      "Initial HLT salts are mixed into the mash-adjustment shortcuts");
    check($("vessel").value === "logger-mash", "Mash readings do not target the mash vessel");
    $("open-water-preparation").click();
    await wait(async () => $("composer").dataset.stage === "strike_water" &&
      $("vessel").value === "logger-hlt" && await synced(),
      "HLT preparation followed the recipe's mash heating vessel");
    check($("stage-title").textContent.includes("HLT"), "Initial water-treatment purpose is unclear");
    $("phase-water-shortcuts").scrollIntoView({block: "start", behavior: "instant"});
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    const button = [...$("water-presets").querySelectorAll("button")].find(button => button.textContent === "Gypsum");
    const box = button.getBoundingClientRect();
    waterFlowScroll = scrollY;
    return {passed: true, checks, point: {x: box.x + box.width / 2, y: box.y + box.height / 2}};
  } else if (which === "water-flow-hlt-entry") {
    await wait(() => $("addition-name").value === "Gypsum" && document.activeElement === $("amount"),
      "HLT Gypsum did not open locally");
    check(Math.abs(scrollY - waterFlowScroll) <= 24 && !$("amount").value,
      "Initial HLT shortcut jumps away or invents a quantity");
    input("amount", "3 g");
    const box = $("save-addition").getBoundingClientRect();
    return {passed: true, checks, point: {x: box.x + box.width / 2, y: box.y + box.height / 2}};
  } else if (which === "water-flow-hlt-saved") {
    await wait(async () => (await currentEntries()).some(entry => entry.kind === "addition" &&
      entry.data.name === "Gypsum" && entry.data.vessel_id === "logger-hlt" &&
      entry.data.measurement_stage === "strike_water" && !entry.pending) && await synced(),
      "Initial Gypsum was not saved to HLT preparation");
    waterFlowHltId = (await currentEntries()).find(entry => entry.data.name === "Gypsum").entry_id;
    check($("water-return").textContent === "Back to Early mash" && !$("water-return").hidden &&
      $("addition-follow-actions").contains($("water-return")),
      "Returning to mash requires leaving the quantity area");
    const box = $("water-return").getBoundingClientRect();
    return {passed: true, checks, point: {x: box.x + box.width / 2, y: box.y + box.height / 2}};
  } else if (which === "water-flow-mash-ready") {
    await wait(async () => $("stage-title").textContent === "2 · Early mash" &&
      $("vessel").value === "logger-mash" && await synced(), "Return to mash changed the target");
    input("ph", "5.34"); input("ph-temperature", "70");
    $("entry-form").requestSubmit();
    await wait(async () => (await currentEntries()).some(entry => entry.kind === "ph" &&
      entry.data.value === 5.34 && entry.data.vessel_id === "logger-mash" && !entry.pending) &&
      await synced(), "Measured mash pH did not save independently");
    waterFlowPhId = (await currentEntries()).find(entry => entry.kind === "ph" && entry.data.value === 5.34).entry_id;
    input("note", "Measured pH before adding acid.");
    $("phase-water-shortcuts").scrollIntoView({block: "start", behavior: "instant"});
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    check($("additions-area").parentElement === $("phase-water-shortcuts"),
      "Mash acid shortcut and quantity remain separated");
    const button = [...$("water-presets").querySelectorAll("button")].find(button => button.textContent === "Lactic acid");
    const box = button.getBoundingClientRect();
    waterFlowScroll = scrollY;
    return {passed: true, checks, point: {x: box.x + box.width / 2, y: box.y + box.height / 2}};
  } else if (which === "water-flow-mash-entry") {
    await wait(() => $("addition-name").value === "Lactic acid" && document.activeElement === $("amount"),
      "Mash acid shortcut did not focus its local quantity");
    check(Math.abs(scrollY - waterFlowScroll) <= 24 && !$("amount").value &&
      $("vessel").value === "logger-mash", "Mash acid selection jumps away or switches to HLT");
    input("addition-name", "Lactic acid (88%)"); input("amount", "2.5 mL");
    const box = $("save-addition").getBoundingClientRect();
    return {passed: true, checks, point: {x: box.x + box.width / 2, y: box.y + box.height / 2}};
  } else if (which === "water-flow-mash-saved") {
    await wait(async () => (await currentEntries()).some(entry => entry.kind === "addition" &&
      entry.data.name === "Lactic acid (88%)" && entry.data.amount === 2.5 && entry.data.unit === "mL" &&
      entry.data.vessel_id === "logger-mash" && entry.data.measurement_stage === "mash_start" &&
      !entry.pending) && await synced(), "Mash acid was attributed to HLT or the wrong step");
    const stateNow = await state();
    check(stateNow.entries.find(entry => entry.entry_id === waterFlowHltId).data.vessel_id === "logger-hlt" &&
      stateNow.entries.find(entry => entry.entry_id === waterFlowPhId).data.value === 5.34,
      "Mash adjustment rewrote initial HLT treatment or measured pH");
    check($("note").value === "Measured pH before adding acid." && Math.abs(scrollY - waterFlowScroll) <= 80,
      "Saving the adjustment loses the note or bounces to another section");
    $("note-form").requestSubmit();
    await wait(async () => !$("note").value && await synced(), "Independent mash note did not save");
    input("note", "Unfinished observation from Early mash.");
    $("open-water-preparation").click();
    await wait(() => $("composer").dataset.stage === "strike_water", "HLT view did not retain the mash return point");
    // HLT treatments is a stage you chose: kept until CraftBeerPi's next step, then the recipe is followed again
    // (Scott, 12 Nov 2026). The mash note stays a draft there, named with a way back to it.
    recipe.steps[1].status = "D"; recipe.steps[2].status = "A";
    await host(); await wait(synced, "Recipe progress while logging HLT did not settle");
    await wait(() => $("composer").dataset.stage === "boil" && $("water-return").hidden,
      "Recipe progress did not follow on to the boil from HLT treatments");
    const goThere = $("other-drafts").querySelector("button");
    check(!$("other-drafts").hidden && $("other-drafts").textContent.includes("Unsaved in Early mash") &&
      goThere?.getAttribute("aria-label") === "Go to Early mash", "Following the recipe hid the held mash note");
    goThere.click();
    await wait(() => $("stage-title").textContent === "2 · Early mash" &&
      $("note").value === "Unfinished observation from Early mash.",
      "Go there did not return to the mash or lost the held note");
    check($("composer").dataset.stage === "mash_start" && $("vessel").value === "logger-mash",
      "Going back to the mash changed the original stage or vessel");
    input("note", "");
  } else throw new Error("Unknown logger test: " + which);
  return {passed: true, checks};
}
