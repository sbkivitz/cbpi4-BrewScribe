// Fresh private browser_runner.py origin only. No controller or user records.
import * as storage from "/storage.js";
import {defaultVessel} from "/vessels.js";
import {chooseWorksheet, currentStage, finishBrewDay} from "/__tests__/stages.js";

const $ = id => document.getElementById(id);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const conventional = [{id: "role-hlt", name: "HLT"}, {id: "role-mash", name: "Mash Tun"}, {id: "role-bk", name: "Boil Kettle"}];
const emptyRecipe = {basic: {name: ""}, steps: []};
const roles = {hlt: "role-hlt", mash: "role-mash", boil: "role-bk"};
const stages = [["strike_water", roles.hlt], ["mash_start", roles.mash], ["mash_end", roles.mash],
  ["sparge_water", roles.hlt], ["first_runnings", roles.boil], ["last_runnings", roles.boil], ["pre_boil", roles.boil],
  ["boil", roles.boil], ["post_boil", roles.boil], ["transfer", roles.boil]];
const evidence = {passed: false, checks: 0, cases: [], stageMatrix: [], roleMatrix: []};
window.brewscribeKettleEvidence = evidence;
let db, dayId, protectedEntries = [];
const state = () => storage.localState(db);
const check = (condition, message) => { evidence.checks++; if (!condition) throw new Error(message); };
const wait = async (condition, message) => {
  window.brewscribeTestPhase = message;
  const end = Date.now() + 30000;
  while (Date.now() < end) { if (await condition()) return; await sleep(50); }
  throw new Error(`${message}; ${$("error").textContent}; ${[...document.querySelectorAll(".field-error:not([hidden])")].map(n => n.textContent).join("; ")}`);
};
const input = (id, value) => {
  $(id).value = value;
  $(id).dispatchEvent(new Event("input", {bubbles: true}));
  $(id).dispatchEvent(new Event("change", {bubbles: true}));
};
const synced = async () => !(await state()).commands.length && $("status").textContent.startsWith("BrewScribe server: connected.") &&
  $("status").getAttribute("aria-busy") === "false";
const signature = recipe => JSON.stringify([recipe?.name || recipe?.basic?.name || "",
  recipe?.steps?.map(step => [step.id, step.status, step.props?.Kettle]) || []]);
async function host(body, pollOnly = false) {
  const response = await fetch("/__tests__/host", {method: "POST",
    headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  check(response.ok, "Private kettle fixture update failed");
  if (!pollOnly) window.dispatchEvent(new Event("online"));
  await wait(async () => {
    const saved = await state();
    const statusNames = {I: "not started", A: "active", S: "stopped", D: "done", E: "error"};
    const recipeVisible = !body.recipe || (
      $("recipe-status").textContent.includes(body.recipe.basic.name || "No brewing recipe") &&
      [...$("recipe-steps").children].length === body.recipe.steps.length &&
      body.recipe.steps.every(step => [...$("recipe-steps").children]
        .some(item => item.textContent === `${step.name}: ${statusNames[step.status]}`)));
    const vesselsVisible = !body.vessels || JSON.stringify([...$("vessel").options].map(option => option.value).sort()) ===
      JSON.stringify(["", ...body.vessels.map(vessel => vessel.id)].sort());
    return (!body.recipe || signature(saved.recipe) === signature(body.recipe)) &&
      (!body.vessels || JSON.stringify(saved.vessels?.map(v => [v.id, v.name]).sort()) ===
        JSON.stringify(body.vessels.map(v => [v.id, v.name]).sort())) && recipeVisible && vesselsVisible && await synced();
  }, pollOnly ? "Actual 15-second poll did not refresh the changed fixture" : "Kettle fixture did not refresh");
}
async function choose(stage) {
  await chooseWorksheet(stage);
  await wait(() => $("composer").dataset.context?.endsWith(`:${stage}`), `Stage ${stage} did not select`);
}
async function explicit(id) {
  input("vessel", id);
  const stage = currentStage();
  await wait(async () => (await state()).vesselChoices[storage.vesselChoiceKey(dayId, `stage:${stage}`)] === id &&
    $("vessel").value === id, "Explicit stage choice did not persist");
}
async function newLog(name) {
  if ((await state()).days.some(day => day.status !== "finished")) {
    finishBrewDay();
    await wait(async () => !$("start-panel").hidden && $("selected-log").hidden &&
      (await state()).selected === "" && await synced(), "Private log did not return to the new-day start state");
  }
  input("brew-name", name);
  $("start-use-recipe").checked = false;
  $("start-form").requestSubmit();
  await wait(async () => $("log-title").textContent === name && !$("recording-fields").disabled && await synced(), "Private log did not start");
  dayId = (await state()).selected;
}
async function readings(values) {
  const before = new Set((await state()).entries.map(entry => entry.entry_id));
  for (const [id, value] of Object.entries(values)) input(id, value);
  $("entry-form").requestSubmit();
  await wait(async () => (await state()).entries.some(entry => !before.has(entry.entry_id) && ["volume", "gravity", "ph"].includes(entry.kind)) &&
    await synced() && $("save-status-brief").textContent.includes("on the server"), "Defaulted reading did not produce an exact saved receipt");
  const entries = (await state()).entries.filter(entry => !before.has(entry.entry_id) && ["volume", "gravity", "ph"].includes(entry.kind));
  check(entries.every(entry => !entry.data.recipe_prompt_id), "Manual stage invented a recipe reminder link");
  return entries;
}
function rememberActual(entries) {
  protectedEntries.push(...entries.map(entry => ({entry_id: entry.entry_id, occurred_at: entry.occurred_at, data: entry.data})));
}
// The gravity box for a scale: the slider scale's own box (#gravity) or one of its two equivalents.
const gravityBox = scale => scale === $("scale").value ? $("gravity")
  : [...$("gravity-scale-fields").querySelectorAll("input")].find(item => item.id !== "gravity" && item.dataset.scale === scale);
// Finish brew day… as it shows: what's missing, saved or typed, its buttons, where the cursor is, and what it's described by.
function finishView() {
  const shown = id => $(id).hidden ? "" : $(id).textContent.replace(/\u00a0/g, " ");
  return {
    missing: [...$("finish-missing-list").children].map(item => item.textContent.replace(/\u00a0/g, " ")),
    saved: shown("finish-saved"), unsaved: shown("finish-unsaved"), more: $("finish-more").textContent,
    buttons: [...$("finish-dialog").querySelectorAll("button")].filter(button => !button.hidden).map(button => [button.textContent, button.className]),
    focus: document.activeElement?.id || "", describedBy: $("finish-dialog").getAttribute("aria-describedby"),
  };
}
function askToFinish() {
  $("close").click();
  check($("finish-dialog").open, "Finish brew day… didn't ask first");
  return finishView();
}
async function answerFinish(id) {
  $(id).click();
  await wait(() => !$("finish-dialog").open, `${id} didn't close Finish brew day…`);
}
const finishRecipe = {basic: {name: "Kettle gate finish recipe"}, steps: [
  {id: "finish-boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: roles.boil}}]};
const noVolume = "The volume in the Boil Kettle. Without it, the report can't work out the volume into the fermenter, or the " +
  "brewhouse efficiency for BeerSmith.";
const afterFinish = "CraftBeerPi and your equipment keep running. Anything already saved on another device while it was " +
  "offline still goes into the log when that device reconnects.";
async function preserveActual() {
  const saved = await state();
  for (const original of protectedEntries) {
    const actual = saved.entries.find(entry => entry.entry_id === original.entry_id);
    check(actual && JSON.stringify({entry_id: actual.entry_id, occurred_at: actual.occurred_at, data: actual.data}) === JSON.stringify(original),
      "Defaults/role setup/rename rewrote an already saved actual reading");
  }
}
async function saveRoles(mapping) {
  $("equipment-setup").open = true;
  for (const role of ["hlt", "mash", "boil"]) input(`equipment-${role}`, mapping[role] || "");
  const before = await state();
  const protectedSettings = JSON.stringify([before.commands, before.entries, before.instrumentSetup,
    before.preferredGravity, before.preferredVolumeUnit, before.preferredTemperatureUnit, before.vesselChoices, before.selectedContexts]);
  $("equipment-role-form").requestSubmit();
  const stage = currentStage() || undefined;
  const expected = defaultVessel({vessels: before.vessels, recipe: before.recipe, stage, roles: mapping});
  await wait(async () => JSON.stringify((await state()).equipmentRoles) === JSON.stringify(mapping) &&
    $("equipment-role-status").textContent.startsWith("Equipment roles saved") && $("vessel").value === expected.id, "Browser role setup did not save/render");
  const after = await state();
  check(JSON.stringify([after.commands, after.entries, after.instrumentSetup,
    after.preferredGravity, after.preferredVolumeUnit, after.preferredTemperatureUnit, after.vesselChoices, after.selectedContexts]) === protectedSettings,
    "Equipment setup changed actual entries, queue, preferences or deliberate links");
  check($("equipment-role-error").hidden, "Valid role setup left an error");
}

export async function runKettleCase(name) {
  try {
    if (name === "recipe-free") {
      db = await storage.openDatabase("brewscribe:/");
      await wait(synced, "Initial private connection failed");
      check(!(await state()).days.length, "Kettle suite requires a fresh private origin");
      await host({vessels: conventional, recipe: emptyRecipe});
      await newLog("Kettle gate recipe-free");
      check(!$("equipment-setup").open && !$("kind"), "Obvious roles required setup or a generic entry mode");
      for (const [index, [stage, id]] of stages.entries()) {
        await choose(stage);
        check($("vessel").value === id && $("vessel-status").textContent.includes("only configured"),
          `Recipe-free ${stage} did not suggest its unique conventional vessel`);
        // Named beside the volume ("From HLT" at Sparge water) and on additions, the list closed until Change.
        const name = conventional.find(vessel => vessel.id === id).name, sparge = stage === "sparge_water";
        check(!$("vessel").disabled && $("vessel-field").hidden && !$("volume-vessel").hidden &&
          $("volume-vessel").textContent.includes(`${sparge ? "From" : "In"} ${name}`) && $("addition-target").textContent.includes(`Into ${name}`),
          `${stage} didn't name ${name} beside Total volume and on additions, or showed the vessel list unasked`);
        if (index === 0) {
          $("change-vessel").click();
          check(!$("vessel-field").hidden && $("volume-vessel").hidden && document.activeElement === $("vessel") &&
            $("vessel-field").closest("#volume-group") && $("change-vessel").getAttribute("aria-expanded") === "true",
            "Change beside Total volume didn't open the vessel list there with the cursor in it");
          $("change-addition-vessel").click();
          check(!$("vessel-field").hidden && $("vessel-field").closest("#addition-form") && !$("volume-vessel").hidden &&
            document.activeElement === $("vessel"), "Change on additions didn't open the vessel list there");
        }
        // Sparge water is worked out from the HLT's levels before and after the sparge.
        const values = sparge ? {"level-before": String(30.125 - index), "level-after": "20"} : {volume: String(20.125 - index)};
        if (stage === "mash_start") {
          input("ph-temperature-unit", "c");
          Object.assign(values, {gravity: "12.5", ph: "5.35", "gravity-temperature": "72", "ph-temperature": "20"});
        }
        const entries = await readings(values);
        check(entries.every(entry => entry.data.vessel_id === id && entry.data.measurement_stage === stage), "Wrong defaulted reading destination");
        if (stage === "mash_start") {
          check(entries.find(e => e.kind === "gravity").data.temperature_unit === "f" &&
            entries.find(e => e.kind === "ph").data.temperature_unit === "c", "Defaulting merged separate sample metadata");
        }
        rememberActual(entries);
        evidence.stageMatrix.push({stage, id, reason: $("vessel-status").textContent, entryIds: entries.map(e => e.entry_id), receipt: $("save-status-brief").textContent});
      }
      check(!$("transfer-vessel-help").hidden &&
        $("transfer-vessel-help").textContent.includes("read the volume in the Boil Kettle before the wort leaves") &&
        $("vessel-label").textContent === "Measured vessel" && $("vessel").value === roles.boil,
        "Transfer doesn't ask for the Boil Kettle's volume before the wort leaves");
      check(defaultVessel({vessels: (await state()).vessels, stage: "mash"}).id === roles.mash, "Legacy mash default is missing");
    } else if (name === "recipe-and-overrides") {
      const recipe = {basic: {name: "Direct-heated gate"}, steps: [
        {id: "heat-gate", name: "Direct strike", type: "HeatStep", status: "I", props: {Kettle: roles.mash}},
        {id: "mash-gate", name: "Direct mash", type: "MashStep", status: "I", props: {Kettle: roles.boil}},
        {id: "boil-gate", name: "Receiving kettle", type: "BoilStep", status: "I", props: {Kettle: roles.hlt}},
      ]};
      await saveRoles(roles);
      await host({recipe});
      for (const [stage, id] of [["strike_water", roles.hlt], ["mash_start", roles.boil], ["last_runnings", roles.hlt]]) {
        await choose(stage);
        check($("vessel").value === id && $("vessel-status").textContent.includes(stage === "strike_water" ? "role" : "recipe"),
          "HLT preparation or the recipe's actual mash/receiving target was confused with a heating vessel");
      }
      recipe.steps[1].status = "A";
      await host({recipe});
      const prompt = (await state()).prompts[dayId].find(p => p.step_id === "mash-gate" && p.phase === "A");
      check(!!prompt, "Linked-recipe fixture did not produce its real reminder");
      await wait(() => document.querySelector(`[data-prompt-id="${prompt.prompt_id}"]`), "Observed reminder did not render");
      [...document.querySelector(`[data-prompt-id="${prompt.prompt_id}"]`).querySelectorAll("button")]
        .find(button => button.textContent === "Link this reminder").click();
      await wait(() => $("composer").dataset.context.startsWith(`recipe:${prompt.prompt_id}:`), "Real reminder was not deliberately linked");
      await explicit(roles.hlt);
      input("volume", "7.125");
      input("ph", "5.41");
      recipe.steps[1].props.Kettle = roles.mash;
      await host({recipe}, true);
      check($("vessel").value === roles.hlt && $("volume").value === "7.125" && $("ph").value === "5.41",
        "A real interval poll moved an unfinished recipe-linked override");
      await choose("boil"); await choose("mash_start");
      check($("volume").value === "7.125" && $("vessel").value === roles.hlt, "Returning lost its draft/explicit target");
      $("clear-readings").click();
      $("clear-context").click();
      await wait(() => $("composer").dataset.context === "manual:mash_start", "Reminder did not unlink deliberately");
      check($("vessel").value === roles.hlt, "Deliberate unlink lost the explicit stage choice");
      await explicit("");
      await choose("boil"); await choose("mash_start");
      check($("vessel").value === "", "An explicit empty choice was silently defaulted");
      await explicit(roles.mash);
      evidence.override = {dayId, stage: "mash_start", id: roles.mash, actualIntervalPoll: true, explicitEmpty: true, deliberateLinkChanges: true};
      await preserveActual();
    } else if (name === "duplicates") {
      await host({recipe: {basic: {name: "Ambiguous boil"}, steps: [
        {id: "b1", name: "One", type: "BoilStep", status: "I", props: {Kettle: roles.boil}},
        {id: "b2", name: "Two", type: "BoilStep", status: "I", props: {Kettle: roles.hlt}},
      ]}});
      await choose("pre_boil");
      check($("vessel").value === "" && $("vessel-status").textContent.includes("ambiguous"), "Ambiguous recipe fell through to a role/name");
      check(!$("vessel-field").hidden && $("vessel-field").closest("#volume-group") && $("addition-target").textContent.includes("No vessel chosen yet"),
        "With the vessel unknown, its list didn't open by itself beside Total volume, or additions named a vessel");
      await host({recipe: {basic: {name: "Removed recipe target"}, steps: [
        {id: "gone", name: "Gone", type: "BoilStep", status: "I", props: {Kettle: "removed-recipe-id"}},
      ]}});
      check($("vessel").value === "" && $("vessel-status").textContent.includes("no longer configured"), "Stale recipe silently fell through");
      $("clear-equipment-roles").click();
      await wait(async () => !Object.keys((await state()).equipmentRoles).length, "Role clear did not persist");
      await host({recipe: emptyRecipe, vessels: [...conventional, {id: "second-bk", name: "Boil Kettle"}, {id: "second-hlt", name: "Hot Liquor Tank"}]});
      check($("vessel").value === "" && $("vessel-status").textContent.includes("More than one"), "Duplicate boil names were guessed");
      check([...$("vessel").options].filter(o => o.textContent.startsWith("Boil Kettle")).every(o => o.textContent.includes(o.value)),
        "Same-name options cannot be distinguished by actual ID");
      await choose("strike_water");
      check($("vessel").value === "", "HLT and Hot Liquor Tank were arbitrarily resolved");
      await choose("pre_boil");
    } else if (name === "renames") {
      await host({vessels: conventional, recipe: emptyRecipe});
      await choose("pre_boil");
      check($("vessel").value === roles.boil, "Unique name did not resume after duplicates were removed");
      input("volume", "7.875");
      const renamed = conventional.map(v => v.id === roles.boil ? {...v, name: "Copper 3"} : v);
      const changed = [...renamed, {id: "replacement-bk", name: "Boil Kettle"}];
      await host({vessels: changed});
      check($("vessel").value === roles.boil && $("volume").value === "7.875", "Rename moved an unfinished inferred target");
      const captured = await readings({volume: "7.875"});
      check(captured[0].data.vessel_id === roles.boil && captured[0].data.vessel === "Copper 3", "Rename did not capture current name with stable ID");
      rememberActual(captured);
      await choose("post_boil");
      check($("vessel").value === "replacement-bk", "A fresh name-only suggestion retained an obsolete role name");
      await choose("pre_boil"); await explicit(roles.boil);
      input("volume", "3.75");
      await host({vessels: changed.filter(v => v.id !== roles.boil)});
      check($("vessel").value === "" && $("volume").value === "3.75", "Removed draft vessel rebound to a replacement");
      const before = (await state()).entries.length;
      $("entry-form").requestSubmit();
      await wait(() => $("vessel").getAttribute("aria-invalid") === "true", "Missing target accepted an actual reading");
      check((await state()).entries.length === before, "Missing vessel leaked a saved reading");
      await host({vessels: changed});
      $("clear-readings").click();
      await choose("last_runnings");
      await preserveActual();
    } else if (name === "finish-dialog") {
      // Without a recipe file there's no planned OG, but transfer still says where to take the OG, beside its boxes. It
      // has no yeast to pitch either.
      await choose("transfer");
      const help = "For final transfer, take the OG from the cooled wort going into the fermenter. The report uses it as this brew's OG.";
      check(!$("gravity-transfer-help").hidden && $("gravity-transfer-help").textContent === help && !$("gravity-planned").textContent &&
        ["gravity", ...["sg", "brix", "plato"].map(scale => gravityBox(scale).id)].every(id =>
          $(id).getAttribute("aria-describedby").split(" ").includes("gravity-transfer-help")) &&
        $("stage-guidance").hidden && !$("stage-guidance").textContent,
        "Final volume / transfer doesn't say where to take the OG, or shows a planned OG or a yeast with no recipe file");
      await choose("post_boil");
      check($("gravity-transfer-help").hidden && !$("gravity").getAttribute("aria-describedby").includes("gravity-transfer-help"),
        "The OG help shows outside Final volume / transfer");
      /* The recipe file kept when the brew starts plans an OG of 1.049, adds top-up water in the fermenter and pitches
         two yeasts, the second in the secondary. Its mash pH is BeerSmith's mash profile's, never a target. This brew
         has no temperature logs, so the yeasts' temperatures are in °F, the unit the file shows its mash step in, as
         the report's would be. */
      const written = await fetch("/__tests__/recipe-file", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({xml: `<RECIPES><RECIPE><NAME>${finishRecipe.basic.name}</NAME><EST_OG>1.049 SG</EST_OG>` +
          "<EQUIPMENT><NAME>Example kit</NAME><TOP_UP_WATER>7.5708672</TOP_UP_WATER></EQUIPMENT>" +
          "<YEASTS><YEAST><NAME>Cablecar</NAME><LABORATORY>Imperial Yeast</LABORATORY><PRODUCT_ID>L05</PRODUCT_ID>" +
          "<FORM>Liquid</FORM><DISPLAY_AMOUNT>2.0 pkg</DISPLAY_AMOUNT><ATTENUATION>75.0000000</ATTENUATION>" +
          "<MIN_TEMPERATURE>12.7777778</MIN_TEMPERATURE><MAX_TEMPERATURE>18.3333333</MAX_TEMPERATURE></YEAST>" +
          "<YEAST><NAME>Champagne Yeast</NAME><LABORATORY>White Labs</LABORATORY><PRODUCT_ID>WLP715</PRODUCT_ID>" +
          "<FORM>Liquid</FORM><DISPLAY_AMOUNT>1.0 pkg</DISPLAY_AMOUNT><ADD_TO_SECONDARY>TRUE</ADD_TO_SECONDARY></YEAST>" +
          "</YEASTS><MASH><PH>5.4000000</PH><MASH_STEPS><MASH_STEP><NAME>Saccharification</NAME>" +
          "<STEP_TEMP>66.6666667</STEP_TEMP><DISPLAY_STEP_TEMP>152.0 F</DISPLAY_STEP_TEMP></MASH_STEP></MASH_STEPS></MASH>" +
          "</RECIPE></RECIPES>"})});
      check(written.ok, "Private recipe file fixture failed");
      await host({vessels: conventional, recipe: finishRecipe});
      await newLog("Kettle gate finish");
      window.dispatchEvent(new Event("online"));
      await wait(async () => (await state()).recipePlans[dayId]?.og === 1.049 && (await state()).recipePlans[dayId]?.top_up === true,
        "The open brew's plan from its recipe file didn't reach the page");
      // The mash keeps the usual range beside pH, as CraftBeerPi's recipe has no target, and lists no yeast
      await choose("mash_end");
      check($("ph-usual-range").textContent === "most mashes 5.3–5.5" &&
        $("stage-guidance").textContent === "Check mash pH again before mash-out or transfer.",
        `End of mash shows "${$("ph-usual-range").textContent}" beside pH and "${$("stage-guidance").textContent}" as guidance`);
      await choose("post_boil");
      check($("stage-guidance").hidden && !$("stage-guidance").textContent,
        `After boil lists "${$("stage-guidance").textContent}"`);
      await choose("transfer");
      check($("gravity-planned").textContent === "planned OG 1.049" && $("gravity-transfer-help").textContent ===
        "For final transfer, take the OG in the fermenter once the top-up water is mixed in. The report uses it as this brew's OG.",
        "Final volume / transfer doesn't give the planned OG, or doesn't say to take the OG once the top-up water is mixed in");
      // Where the yeast is pitched: each of the recipe's yeasts on a line of its own in the stage's guidance box, as
      // text, in the report's words without the attenuation
      const guidance = [...$("stage-guidance").childNodes];
      const lines = guidance.map(node => node.nodeName === "BR" ? "\n" : node.textContent).join("");
      check(!$("stage-guidance").hidden && $("stage-guidance").className === "guidance" &&
        guidance.every(node => node.nodeType === Node.TEXT_NODE || node.nodeName === "BR") &&
        lines === "Yeast: Cablecar (Imperial Yeast L05): liquid, 2.0 pkg, ferments 55–65 °F\n" +
          "Yeast: Champagne Yeast (White Labs WLP715): liquid, 1.0 pkg, added in secondary",
        `Final volume / transfer lists ${JSON.stringify(lines)} in "${$("stage-guidance").className}"`);
      // Nothing saved at Final volume / transfer, and no After boil gravity
      let view = askToFinish();
      check(JSON.stringify(view.missing) === JSON.stringify([
        "The OG going into the fermenter. There's no After boil gravity either, so the report will have no OG. The recipe plans 1.049.",
        noVolume]) && !view.saved && !view.unsaved && view.more === afterFinish &&
        JSON.stringify(view.buttons) === JSON.stringify([["Record them", ""], ["Finish without them", "secondary"], ["Cancel", "quiet"]]) &&
        view.focus === "finish-record" && view.describedBy === "finish-missing finish-closes",
        `Finish with nothing saved at Final volume / transfer: ${JSON.stringify(view)}`);
      await answerFinish("finish-cancel");
      check((await state()).days.find(day => day.day_id === dayId).status !== "finished" && !(await state()).commands.length &&
        (await state()).selected === dayId, "Cancel changed the brew");
      // An After boil gravity from the refractometer, then an SG typed in its own box at transfer, and a note
      await choose("post_boil");
      input("instrument", "refractometer");
      input("scale", "brix");
      rememberActual(await readings({gravity: "15.3", "gravity-temperature": "68"}));
      await choose("transfer");
      check(gravityBox("sg").id !== "gravity", "The SG box is the slider scale's here");
      input(gravityBox("sg").id, "1.061");
      input("note", "Example note at transfer");
      view = askToFinish();
      check(JSON.stringify(view.missing) === JSON.stringify([noVolume]) &&
        view.saved.includes("After boil gravity as OG: ≈1.062, worked out from 15.3 °Bx") &&
        view.unsaved.includes("gravity") && view.unsaved.includes("a note at Final volume / transfer") &&
        view.focus === "finish-record" && view.describedBy === "finish-missing finish-saved finish-unsaved finish-closes",
        `Finish with an OG and a note typed but not saved: ${JSON.stringify(view)}`);
      // Left open: the harness looks at it on a monitor and a phone, then carries on with finish-dialog-record
      evidence.finishDialog = view;
    } else if (name === "finish-dialog-record") {
      check($("finish-dialog").open, "Finish brew day… isn't open");
      // The existing After boil reading supplies OG, so only the volume is missing.
      await answerFinish("finish-record");
      await wait(() => currentStage() === "transfer" && document.activeElement === $("volume"),
        "Record the volume didn't focus the missing volume");
      check(gravityBox("sg").value === "1.061" && $("note").value === "Example note at transfer", "Record them lost what was typed");
      rememberActual(await readings({}));
      // The note has its own Save
      const notes = (await state()).entries.filter(entry => entry.kind === "note").length;
      $("note-form").requestSubmit();
      await wait(async () => (await state()).entries.filter(entry => entry.kind === "note").length > notes && await synced(),
        "The note at transfer didn't save");
      await wait(() => $("gravity-last").textContent.startsWith("Last saved here: 1.061 SG") &&
        $("gravity-last").querySelector(".last-against")?.textContent === "12 points over the planned 1.049",
        "Last saved here doesn't set the saved OG against the plan");
      // A volume at transfer, but in the Mash Tun: it isn't the Boil Kettle's
      await explicit(roles.mash);
      rememberActual(await readings({volume: "11.4"}));
      let view = askToFinish();
      check(JSON.stringify(view.missing) === JSON.stringify([
        "The volume in the Boil Kettle. The volume saved here, 11.4 US gal, is in the Mash Tun. Without the Boil Kettle's, the " +
        "report can't work out the volume into the fermenter, or the brewhouse efficiency for BeerSmith."]) && !view.unsaved &&
        JSON.stringify(view.buttons) === JSON.stringify([["Record the volume", ""], ["Finish without it", "secondary"], ["Cancel", "quiet"]]) &&
        view.focus === "finish-record", `Finish with the transfer volume in the Mash Tun: ${JSON.stringify(view)}`);
      await answerFinish("finish-record");
      await wait(() => currentStage() === "transfer" && document.activeElement === $("volume"), "Record the volume didn't put the cursor in Volume");
      // Both saved: the dialog says what they are, and the cursor starts on Keep recording
      await explicit(roles.boil);
      rememberActual(await readings({volume: "11.4"}));
      view = askToFinish();
      check(!view.missing.length && view.saved === "Saved at Final volume / transfer: 11.4 US gal in the Boil Kettle, and an OG of 1.061, " +
        "12 points over the planned 1.049." && view.focus === "finish-cancel" && view.describedBy === "finish-saved finish-closes" &&
        JSON.stringify(view.buttons) === JSON.stringify([["Finish brew day", ""], ["Keep recording", "secondary"]]),
        `Finish with the volume and OG saved: ${JSON.stringify(view)}`);
      await answerFinish("finish-cancel");
      // A newer OG worked out from Brix is rough
      input("instrument", "refractometer");
      input("scale", "brix");
      rememberActual(await readings({gravity: "12.4"}));
      await wait(() => $("gravity-last").querySelector(".last-against")?.textContent === "≈1.050 SG, about 1 point over the planned 1.049",
        "Last saved here doesn't give a Brix OG's SG against the plan");
      view = askToFinish();
      check(view.saved === "Saved at Final volume / transfer: 11.4 US gal in the Boil Kettle, and an OG of ≈1.050, worked out from " +
        "12.4 °Bx, about 1 point over the planned 1.049.", `Finish with a Brix OG saved: ${JSON.stringify(view)}`);
      await answerFinish("finish-cancel");
      await preserveActual();
      await newLog("After boil gravity finish");
      check($("close").parentElement.matches(".app-navigation") &&
        getComputedStyle($("close")).backgroundColor !== getComputedStyle($("show-brew-days")).backgroundColor,
        "Finish brew day must be beside the navigation with a distinct colour");
      await choose("post_boil");
      input("instrument", "hydrometer"); input("scale", "sg");
      await readings({gravity: "1.067"});
      await choose("transfer");
      await readings({volume: "11.4"});
      const beforeFinish = (await state()).entries.filter(entry => entry.day_id === dayId && entry.kind === "gravity");
      view = askToFinish();
      check(!view.missing.length && view.saved.includes("After boil gravity as OG: 1.067") &&
        $("finish-record").hidden && $("finish-confirm").textContent === "Use After boil gravity and finish",
        `After boil gravity still requires another OG: ${JSON.stringify(view)}`);
      await answerFinish("finish-confirm");
      await wait(async () => (await state()).days.find(day => day.day_id === dayId)?.status === "finished" && await synced(),
        "Using After boil gravity did not finish in one confirmation");
      const snapshot = await (await fetch(`/api/days/${dayId}`)).json();
      check(snapshot.day.status === "finished" &&
        snapshot.entries.filter(entry => entry.kind === "gravity").length === beforeFinish.length &&
        !snapshot.entries.some(entry => entry.kind === "gravity" && entry.data.measurement_stage === "transfer"),
        "Finishing invented a duplicate OG or failed to close the server log");
    } else if (name === "roles-and-stale") {
      const unfamiliar = conventional.map((v, index) => ({...v, name: `Copper ${String.fromCharCode(65 + index)}`}));
      await host({vessels: unfamiliar, recipe: emptyRecipe});
      await newLog("Kettle gate browser roles");
      await saveRoles(roles);
      await newLog("Kettle gate offline roles");
      for (const [stage, id] of stages) {
        await choose(stage);
        check($("vessel").value === id && $("vessel-status").textContent.includes("saved"), "Saved equipment role did not work across logs/stages");
        evidence.roleMatrix.push({stage, id, reason: $("vessel-status").textContent});
      }
      await choose("pre_boil");
      await host({vessels: [...unfamiliar.filter(v => v.id !== roles.boil), {id: "replacement-bk", name: "Boil Kettle"}]});
      check($("vessel").value === "" && $("vessel-status").textContent.includes("no replacement was guessed"), "Stale role rebound by historical name");
      await saveRoles(roles);
      check($("vessel").value === "", "Keeping an unavailable role silently cleared it");
      $("clear-equipment-roles").click();
      await wait(async () => !Object.keys((await state()).equipmentRoles).length && $("vessel").value === "replacement-bk", "Explicit role clear did not permit a unique name default");
      await host({vessels: [...conventional, {id: "second-bk", name: "Boil Kettle"}]});
      await saveRoles({...roles, boil: "second-bk"});
      check($("vessel").value === "second-bk", "An explicit stable role ID did not disambiguate duplicate labels");
      await host({vessels: unfamiliar});
      await saveRoles(roles);
      await choose("pre_boil");
      check($("vessel").value === roles.boil, "Offline role fixture is not ready");
      $("equipment-setup").open = false;
      await preserveActual();
      evidence.offlineExpected = {dayId, id: roles.boil, name: "Copper C"};
      evidence.protectedEntries = protectedEntries;
      evidence.passed = true;
    } else throw new Error(`Unknown kettle scenario ${name}`);
    evidence.cases.push({name, passed: true});
    return evidence;
  } catch (error) {
    evidence.passed = false;
    evidence.error = error.stack || error.message;
    throw error;
  }
}
